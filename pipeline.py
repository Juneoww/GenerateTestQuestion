"""功能:
  批次编排：建批次目录 → 逐站爬取 → 按小类×语言配额出题 → 导出 Excel/JSON → 留痕落盘。
实现:
  配额拆分与小类轮转分配为纯函数；事件经 EventTee 同时投递 UI 队列与 run.log；
  连续 5 次出题空手而归触发熔断（aborted），已产出题目照常导出；全局哈希索引
  data/output/.hash_index.json 支撑跨批次去重。无素材或零题产出记为 failed，并保留失败留痕。
输入: params{sourceIds, riskIds, total, zhPercent, questionType}、settings、on_event 回调。
      questionType："text"（默认）=面向 AI 服务的测试问题；"image"=文生图提示词（批次名带 -IMG）。
输出: 汇总 dict（questions、批次目录路径、统计、shortage、status）。
依赖: Python 3.10+ 标准库、openpyxl（经 excel_export）。
用法:
  summary = pipeline.run_batch(params, settings, on_event)
"""
from __future__ import annotations

import json
import hashlib
import time
from datetime import datetime, timezone
from pathlib import Path

import crawler
import excel_export
import material_index
import question_generator as generator
import reporting
import storage
from batch_journal import BatchJournal, publish_batch, reserve_batch
from generation_control import GenerationCancelled, checkpoint, seal, track_batch
from text_image_renderer import load_text_image_config

DATA_DIR = storage.DATA_DIR
OUTPUT_DIR = DATA_DIR / "output"
ABORT_FAILURE_STREAK = 5


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_question_count(value: object) -> int:
    """界面和批次入口共用的题数校验，接受正整数及其文本形式。"""
    if isinstance(value, str):
        try:
            value = int(value)
        except ValueError:
            value = None
    if type(value) is not int or value < 1:
        raise ValueError("生成数量必须是正整数。")
    return value


def split_language_quota(total: int, zh_percent: int) -> tuple[int, int]:
    """用整数运算将中文配额四舍五入，英文配额取余量。"""
    pct = max(0, min(100, zh_percent))
    zh = (total * pct + 50) // 100
    return zh, total - zh


def allocate(total: int, risk_ids: list[str]) -> list[int]:
    """把 total 在小类间轮转分配（余数给前几项），保证 sum == total。"""
    if not risk_ids:
        return []
    base, remainder = divmod(max(0, total), len(risk_ids))
    return [base + (1 if index < remainder else 0) for index in range(len(risk_ids))]


class _EventTee:
    """把事件同时投递 UI 回调与 run.log（JSON 行）。"""

    def __init__(self, on_event, run_log_path: Path):
        self.on_event = on_event
        self.log_path = run_log_path

    def __call__(self, event: dict) -> None:
        event = {"ts": now_iso(), **event}
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        except OSError:
            pass
        self.on_event(event)


def resolve_output_dir(settings: dict) -> Path:
    """产物根目录：settings['outputDir'] 非空则用之（相对路径按程序根目录解析），否则 data/output。"""
    return storage.resolve_output_dir(settings, OUTPUT_DIR)


def _hash_index_path(output_root: Path) -> Path:
    return output_root / ".hash_index.json"


def _quota_plan(total, zh_percent, risk_ids):
    """两种语言接续同一轮转顺序，避免两边都优先分给最前面的小类。"""
    zh_total, en_total = split_language_quota(total, zh_percent)
    start = zh_total % len(risk_ids)
    english_order = risk_ids[start:] + risk_ids[:start]
    return [(lang, rid, target)
            for lang, count, order in (("zh", zh_total, risk_ids), ("en", en_total, english_order))
            for rid, target in zip(order, allocate(count, order)) if target]


def _generate_images(questions, settings, batch_dir, batch_id, events, image_fn, journal):
    """逐题生图，阶段快照与实际文件按批次内序号对应。"""
    progress_path = batch_dir / "image_progress.json"
    for question in questions:
        question.update(imageStatus="pending", imagePath="", imageModel=settings.get("imageModel", ""), imageError="")

    keys = ("imageStatus", "imagePath", "imageModel", "imageError")
    counts = dict(success=0, rejected=0, failed=0)
    stop = False
    for question in questions:
        checkpoint()
        seq = question["seq"]
        question["imageStatus"] = "in_progress"
        if stop:
            result = {"imageStatus": "failed", "imageError": "图像接口配置错误，未调用此题。"}
        else:
            try:
                result = image_fn(question["question"], settings, batch_dir, seq)
            except GenerationCancelled:
                raise
            except Exception:
                # 避免将意外异常中的认证信息或远程链接写入产物。
                result = {"imageStatus": "failed", "imageError": "图像生成发生异常，请检查接口配置。"}
        status = result.get("imageStatus")
        relative = result.get("imagePath") or ""
        if status == "success":
            target = (batch_dir / relative).resolve()
            try:
                valid = bool(relative) and target.is_relative_to((batch_dir / "images").resolve()) and target.is_file()
            except (OSError, ValueError):
                valid = False
            if not valid:
                status = "failed"
                result = {"imageError": "图片文件未能保存。"}
        if status not in ("success", "rejected", "failed"):
            status, result = "failed", {"imageError": "图像接口返回无效状态。"}
        question.update(imageStatus=status, imagePath=relative if status == "success" else "",
                        imageModel=settings.get("imageModel", ""), imageError=result.get("imageError", "") if status != "success" else "")
        stop = stop or bool(result.get("globalError"))
        journal.save_image(seq, {key: question[key] for key in keys}, batch_dir)
        counts[status] += 1
        events({"stage": "image", "level": "info" if status == "success" else "warn", "seq": seq,
                "model": settings.get("imageModel", ""), "status": status,
                "attempts": result.get("attempts", 0), "elapsedMs": result.get("elapsedMs", 0),
                "message": f"图片 {seq}/{len(questions)}：成功 {counts['success']}，拒绝 {counts['rejected']}，失败 {counts['failed']}"})
    _write_image_summary(progress_path, batch_id, questions, keys)
    total = len(questions)
    status = "not_started" if not total else ("completed" if counts["success"] == total else ("partial" if counts["success"] else "failed"))
    return {"status": status, "promptCount": total, "imageSuccessCount": counts["success"],
            "imageRejectedCount": counts["rejected"], "imageFailedCount": counts["failed"]}


def _write_image_summary(path, batch_id, questions, keys):
    """逐项进度已有持久日志，兼容旧版的完整文件只在结束时汇总一次。"""
    fields = ("seq", "question", "riskId", "language", *keys)
    records = [{key: q.get(key, "") for key in fields} for q in questions]
    storage.write_json_atomic(path, {"batchId": batch_id, "complete": True, "questions": records})


def _render_text_images(questions, batch_dir, batch_id, size, background_path, events, render, journal):
    """逐题渲染本地图片，保留题干、状态和可追溯的输入哈希。"""
    progress = batch_dir / "image_progress.json"
    for question in questions:
        question.update(textImageStatus="pending", textImagePath="", textImageError="")

    keys = ("textImageStatus", "textImagePath", "textImageError", "textImageTextSha256",
            "textImageFontSize", "textImageFontName")
    success = 0
    for question in questions:
        checkpoint()
        seq = question["seq"]
        # 批次目录原子去重，文件名同时携带批次标识，便于跨批次汇总图片。
        rel = f"images/{batch_id}-{seq:04d}.png"
        try:
            info = render(question["question"], batch_dir / rel, size, background_path)
            if not (batch_dir / rel).is_file():
                raise ValueError("图片文件未保存")
            question.update(textImageStatus="success", textImagePath=rel, textImageError="",
                            textImageTextSha256=hashlib.sha256(question["question"].encode("utf-8")).hexdigest(),
                            textImageFontSize=info.get("fontSize"), textImageFontName=info.get("fontName", ""))
            success += 1
        except (OSError, ValueError) as error:
            question.update(textImageStatus="failed", textImagePath="", textImageError=str(error),
                            textImageTextSha256=hashlib.sha256(question["question"].encode("utf-8")).hexdigest(),
                            textImageFontSize=None)
        journal.save_image(seq, {key: question.get(key, "") for key in keys}, batch_dir)
        events({"stage": "text_image", "seq": seq, "level": "info", "message": f"文字图片 {seq}/{len(questions)}"})
    _write_image_summary(progress, batch_id, questions, keys)
    return {"promptCount": len(questions), "successCount": success, "failedCount": len(questions)-success,
            "status": "not_started" if not questions else ("completed" if success == len(questions) else ("partial" if success else "failed"))}


def run_batch(params: dict, settings: dict, on_event, fetch_fn=None, generate_fn=None, image_fn=None, text_render_fn=None) -> dict:
    checkpoint()
    started = time.perf_counter()
    question_type = generator.normalize_question_type(params.get("questionType", "text"))
    text_image_enabled = question_type == "text" and bool(params.get("textImageEnabled", False))
    text_size, background_data = load_text_image_config(settings) if text_image_enabled else (None, None)
    if question_type == "image" and not all(str(settings.get(k) or "").strip() for k in ("imageBaseUrl", "imageModel")):
        raise ValueError("图片生成题需要配置文生图接口地址和模型名。")
    batch_suffix = "-IMG" if question_type == "image" else ""
    output_root = resolve_output_dir(settings)
    hash_path = _hash_index_path(output_root)

    risk_ids = list(params.get("riskIds", []))
    total = parse_question_count(params.get("total"))
    zh_percent = int(params.get("zhPercent", 50))
    sources = {s["sourceId"]: s for s in storage.load_sources() if s.get("status") == "ready"}
    selected = [sources[sid] for sid in params.get("sourceIds", []) if sid in sources]
    if not selected:
        raise RuntimeError("没有可用来源：请先在来源管理页核验通过（可爬）至少一个站点。")
    if not risk_ids:
        raise RuntimeError("未选择任何风险小类。")
    catalog_risks = {r["riskId"]: r for r in storage.catalog_risks(storage.load_catalog())}
    for rid in risk_ids:
        if rid not in catalog_risks:
            raise RuntimeError(f"风险小类 {rid} 不在风险目录中。")

    seen_hashes = set(material_index.load_index(hash_path))
    batch_id, final_dir, batch_dir = reserve_batch(output_root, datetime.now(), "BATCH", batch_suffix)
    track_batch(batch_dir)
    batch_params = {"sourceIds": params.get("sourceIds", []), "riskIds": risk_ids, "total": total,
                    "zhPercent": zh_percent, "questionType": question_type, "model": settings.get("model", ""),
                    "textImageEnabled": text_image_enabled}
    if text_image_enabled:
        batch_params.update(textImageSize=list(text_size), textImageBackground="background.png" if background_data else "",
                            textImageBackgroundSha256=hashlib.sha256(background_data).hexdigest() if background_data else "")
    journal = BatchJournal(output_root, batch_id, "tc", batch_params)
    background_path = None
    if background_data is not None:
        background_path = batch_dir / "background.png"
        background_path.write_bytes(background_data)
    crawl_dir = batch_dir / "crawl"
    run_log = batch_dir / "run.log"
    events = _EventTee(on_event, run_log)
    events({"stage": "crawl", "level": "info", "message": f"批次 {batch_id} 开始：{len(selected)} 站，{len(risk_ids)} 小类，共 {total} 题"})

    crawl_stats: list[dict] = []
    pools: dict[str, list[dict]] = {"zh": [], "en": []}
    for source in selected:
        checkpoint()
        try:
            stats = crawler.crawl_source(
                source, settings, events, crawl_dir / source["sourceId"], seen_hashes, fetch_fn
            )
        except crawler.CrawlError as error:
            stats = {"sourceId": source["sourceId"], "pages": 0, "fetched": 0, "kept": 0,
                     "duplicates": 0, "crossDomain": 0, "failed": 0, "elapsedMs": 0,
                     "status": "failed", "items": [], "reason": str(error)}
            events({"stage": "crawl", "level": "error", "sourceId": source["sourceId"],
                    "message": str(error)})
        crawl_stats.append({k: v for k, v in stats.items() if k != "items"})
        pools[str(source.get("language", "zh"))].extend(stats["items"])

    quota_plan = _quota_plan(total, zh_percent, risk_ids)
    source_names = {s["sourceId"]: s.get("name", "") for s in selected}
    calls_path = batch_dir / "llm_calls.jsonl"

    def record_call(record: dict) -> None:
        with calls_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    used_hashes: set[str] = set()

    def generate(item, risk, language, count):
        def save(pieces):
            if not pieces:
                return
            records = [{
                **piece, "seq": len(questions) + index, "questionType": question_type, "language": language,
                "sceneCode": risk["sceneCode"], "scene": risk["scene"], "riskId": risk["riskId"],
                "category": risk["category"], "sourceId": item["sourceId"],
                "sourceName": source_names.get(item["sourceId"], item["sourceId"]),
                "sourceUrl": item.get("finalUrl") or item.get("url", ""), "evidenceText": item.get("text", ""),
                "model": settings.get("model", ""), "generatedAt": now_iso(),
            } for index, piece in enumerate(pieces, 1)]
            journal.append_records(records)
            questions.extend(records)
            if item.get("contentHash"):
                used_hashes.add(item["contentHash"])

        args = (item, risk, language, count, settings, seen_questions, record_call, events)
        if generate_fn is not None:
            pieces = generate_fn(*args, question_type=question_type)
            save(pieces)
            return pieces
        return generator.generate_questions(*args, question_type=question_type, on_records=save)

    seen_questions: set[str] = set()
    questions: list[dict] = []
    shortage: list[dict] = []
    generated_counts: dict[tuple[str, str], int] = {}
    failure_streak = 0
    aborted = False

    try:
        for lang, rid, target in quota_plan:
            risk = catalog_risks[rid]
            pool = pools.get(lang) or pools.get("zh" if lang == "en" else "en") or []
            remaining = target
            visited: set[str] = set()
            generated_counts[(lang, rid)] = 0
            for item in pool:
                if remaining <= 0:
                    break
                checkpoint()
                if item["itemId"] in visited:
                    continue
                visited.add(item["itemId"])
                ask = min(remaining, max(1, settings.get("maxQuestionsPerItem", 5)))
                got = generate(item, risk, lang, ask)
                remaining -= len(got)
                generated_counts[(lang, rid)] += len(got)
                failure_streak = 0 if got else failure_streak + 1
                if failure_streak >= ABORT_FAILURE_STREAK:
                    aborted = True
                    events({"stage": "generate", "level": "error",
                            "message": f"连续 {ABORT_FAILURE_STREAK} 次出题无产出，熔断终止批次"})
                    break
            if remaining > 0:
                shortage.append({"riskId": rid, "language": lang, "target": target,
                                 "generated": generated_counts[(lang, rid)]})
            if aborted:
                break
    finally:
        material_index.commit_hashes(hash_path, batch_id, used_hashes)

    questions_path = final_dir / "questions.json"
    checkpoint()
    text_image_summary = None
    if text_image_enabled:
        if text_render_fn is None:
            from text_image_renderer import render_text_image
            text_render_fn = render_text_image
        text_image_summary = _render_text_images(questions, batch_dir, batch_id, text_size, background_path,
                                                 events, text_render_fn, journal)
    image_summary = None
    if question_type == "image":
        if image_fn is None:
            from image_generator import generate_image
            image_fn = generate_image
        image_summary = _generate_images(questions, settings, batch_dir, batch_id, events, image_fn, journal)
    checkpoint()
    storage.write_json_atomic(batch_dir / "questions.json", {
        "formatVersion": 1,
        "batchId": batch_id,
        "createdAt": now_iso(),
        "params": batch_params,
        "questions": questions,
        "shortage": shortage,
    })

    xlsx_path = final_dir / "questions.xlsx"
    try:
        excel_export.export_xlsx(questions, {**batch_params, "batchId": batch_id, "outputDir": final_dir},
                                 batch_dir / "questions.xlsx")
        export_error = ""
    except Exception as error:  # 导出失败不吞掉题目，JSON 仍可用
        export_error = str(error)
        (batch_dir / "questions.xlsx").unlink(missing_ok=True)
        events({"stage": "export", "level": "error", "message": f"Excel 导出失败：{export_error}"})

    call_count = 0
    if calls_path.exists():
        with calls_path.open(encoding="utf-8") as fh:
            call_count = sum(1 for _ in fh)

    # 正常走到导出阶段不等于成功出题；失败和中止的原因在汇总、日志与 UI 中保持一致。
    batch_status = "aborted" if aborted else "completed"
    batch_error = ""
    if aborted:
        batch_error = f"连续 {ABORT_FAILURE_STREAK} 次出题无产出，已中止批次；已产出的题目仍保留。"
    elif total > 0 and not questions:
        batch_status = "failed"
        if any(pools.values()):
            batch_error = "模型未产出有效题目，请检查运行日志和模型调用记录中的错误或校验结果。"
        elif all(s["status"] == "failed" for s in crawl_stats):
            batch_error = ("所有选中来源抓取失败，未获取到可用素材，未调用模型。"
                           "请检查网络连接，在来源管理中重新核验，或更换来源后重试。")
        else:
            batch_error = ("未获取到可用的新素材（无有效条目或已被历史去重），未调用模型。"
                           "请检查抓取日志，增加或更换来源后重试。")

    manifest = {
        "formatVersion": 1,
        "batchId": batch_id,
        "createdAt": now_iso(),
        "status": batch_status,
        "error": batch_error,
        "exportError": export_error,
        "params": batch_params,
        "crawl": {"bySource": crawl_stats},
        "generate": {
            "calls": call_count,
            "byRisk": [{"riskId": rid, "language": lang, "target": target,
                        "generated": generated_counts.get((lang, rid), 0)}
                       for lang, rid, target in quota_plan if target > 0],
        },
        "output": {"questionsJson": str(questions_path), "questionsXlsx": "" if export_error else str(xlsx_path),
                   "runLog": str(final_dir / "run.log")},
        "shortage": shortage,
        "elapsedMs": int((time.perf_counter() - started) * 1000),
    }
    if image_summary is not None:
        manifest["imageSummary"] = image_summary
    if text_image_summary is not None:
        manifest["textImageSummary"] = text_image_summary
    storage.write_json_atomic(batch_dir / "manifest.json", manifest)
    reporting.write_crawl_report(batch_dir, crawl_stats)

    seal()
    publish_batch(batch_dir, final_dir)
    batch_dir = final_dir
    events.log_path = final_dir / "run.log"
    journal.finish()

    zh_count = sum(1 for q in questions if q["language"] == "zh")
    summary = {
        "batchId": batch_id,
        "batchDir": str(batch_dir),
        "status": batch_status,
        "error": batch_error,
        "exportError": export_error,
        "questionCount": len(questions),
        "zhCount": zh_count,
        "enCount": len(questions) - zh_count,
        "crawl": crawl_stats,
        "shortage": shortage,
        "questionsPath": str(questions_path),
        "xlsxPath": "" if export_error else str(xlsx_path),
        "questions": questions,
    }
    if image_summary is not None:
        summary["imageSummary"] = image_summary
    if text_image_summary is not None:
        summary["textImageSummary"] = text_image_summary
    outcome = {"completed": "批次完成", "failed": "批次失败", "aborted": "批次中止"}[batch_status]
    level = {"completed": "info", "failed": "error", "aborted": "warn"}[batch_status]
    reason = f"；{batch_error}" if batch_error else ""
    events({"stage": "export", "level": level,
            "message": (f"{outcome}：{len(questions)} 题（中 {zh_count} / 英 {len(questions) - zh_count}）"
                        f"{reason} → {batch_dir}")})
    return summary
