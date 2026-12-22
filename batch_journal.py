"""功能：逐次保存合格记录与图片状态，供程序重启后离线找回。
实现：每次追加 JSONL 后刷新到磁盘，按序号合并图片状态，成功交付后清理本次日志。
输入：批次标识、公开参数、合格记录和已完成图片。输出：恢复目录及独立的部分题库。
"""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from itertools import zip_longest
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid

import storage
from generation_control import track_recovery
from owasp_catalog import AGENTIC_FRAMEWORK, LLM_FRAMEWORK


def reserve_batch(root: Path, now: datetime, prefix: str, suffix: str = "") -> tuple[str, Path, Path]:
    """用排他创建的暂存目录预留编号，避开已有成品和已中断批次。"""
    root.mkdir(parents=True, exist_ok=True)
    base = f"{prefix}-{now:%Y%m%d-%H%M%S}"
    number = 0
    while True:
        serial = f"-{number:02d}" if number else ""
        batch_id = base + serial + suffix
        number += 1
        final = root / batch_id
        pending = root / f".{batch_id}.partial"
        recovery = root / "recovery" / batch_id
        if final.exists() or recovery.exists():
            continue
        try:
            pending.mkdir()
        except FileExistsError:
            continue
        if final.exists() or recovery.exists():
            pending.rmdir()
            continue
        return batch_id, final, pending


def publish_batch(staging: Path, final: Path) -> None:
    """同盘目录重命名，发布前不向历史列表暴露半成品。"""
    if final.exists():
        raise FileExistsError(f"目标批次目录已存在，拒绝覆盖：{final}")
    staging.rename(final)


@dataclass
class BatchSnapshot:
    """统一的批次内容，记录本身沿用各题库既有字段。"""
    batch_id: str
    framework: str
    params: dict
    records: list[dict]
    images: dict[int, dict]


def read_history(directory: Path) -> BatchSnapshot:
    """校验整个历史文件再交给界面，兼容早期版本缺失的选填字段。"""
    doc = json.loads((directory / "questions.json").read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not isinstance(doc.get("questions"), list):
        raise ValueError("历史批次缺少题目列表。")
    seen = set()
    for record in doc["questions"]:
        if not isinstance(record, dict) or not isinstance(record.get("question"), str):
            raise ValueError("历史批次中存在无效的题目。")
        seq = record.get("seq")
        if type(seq) is not int or seq < 1 or seq in seen:
            raise ValueError("历史题目序号缺失、重复或无效。")
        seen.add(seq)
        for key in ("riskId", "sceneCode", "category", "language", "sourceName", "sourceUrl", "evidenceText"):
            record[key] = str(record.get(key) or "")
    return BatchSnapshot(directory.name, "tc", doc.get("params", {}), doc["questions"], {})


def _image_path(base: Path, relative: str) -> Path:
    if not isinstance(relative, str) or Path(relative).parent != Path("images"):
        raise ValueError("图片路径无效。")
    path = (base / relative).resolve()
    if path.parent != base.resolve() / "images" or not path.is_file():
        raise ValueError("图片文件缺失或路径无效。")
    return path


def _preserve_image(source: Path, destination: Path) -> None:
    destination.parent.mkdir(exist_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        # 网络盘、非 NTFS 文件系统等环境可能不支持硬链接。
        with source.open("rb") as incoming, destination.open("xb") as saved:
            shutil.copyfileobj(incoming, saved)
            saved.flush()
            os.fsync(saved.fileno())


class BatchJournal:
    """每个批次一个独立目录，不依赖生成中的暂存目录。"""
    def __init__(self, root: Path, batch_id: str, framework: str, params: dict):
        self.directory = Path(root) / "recovery" / batch_id
        self.count = 0
        self._created = False
        self._pictures = []
        public = ("sourceIds", "riskIds", "total", "zhPercent", "questionType", "language",
                  "textImageEnabled", "textImageSize", "model", "sourceBatch", "sourceFramework")
        self.metadata = {
            "formatVersion": 1, "batchId": batch_id, "framework": framework,
            "params": {key: params[key] for key in public if key in params},
            "createdAt": datetime.now().astimezone().isoformat(),
        }

    def _append(self, filename: str, rows: list[dict]) -> None:
        if not self._created:
            self.directory.mkdir(parents=True, exist_ok=False)
            storage.write_json_atomic(self.directory / "metadata.json", self.metadata)
            self._created = True
        with (self.directory / filename).open("ab") as stream:
            for row in rows:
                line = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
                stream.write(line.encode("utf-8") + b"\n")
            stream.flush()
            os.fsync(stream.fileno())

    def append_records(self, records: list[dict]) -> None:
        if records:
            self._append("records.jsonl", records)
            self.count += len(records)
            track_recovery(self.directory, self.count, records)

    def save_image(self, seq: int, fields: dict, base: Path) -> None:
        relative = fields.get("textImagePath") or fields.get("imagePath")
        if relative:
            source = _image_path(base, relative)
            destination = self.directory / "images" / source.name
            _preserve_image(source, destination)
            self._pictures.append(destination)
        self._append("images.jsonl", [{**fields, "seq": seq}])

    def finish(self) -> None:
        """只有最终数据已发布才回收冗余文件。清理失败不影响已发布批次。"""
        if not self._created:
            return
        track_recovery(None, 0)
        for path in [self.directory / name for name in ("metadata.json", "records.jsonl", "images.jsonl")] + self._pictures:
            with suppress(OSError):
                path.unlink(missing_ok=True)
        for directory in (self.directory / "images", self.directory, self.directory.parent):
            with suppress(OSError):
                directory.rmdir()


def _read_rows(path: Path):
    with path.open("rb") as stream:
        for number, line in enumerate(stream, 1):
            # 断电可能只写了末行的一部分。已结束的坏行必须显式报错。
            if not line.endswith(b"\n"):
                break
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{path.name} 第 {number} 行格式错误。")
            yield row


def read_journal(directory: Path) -> BatchSnapshot:
    meta = json.loads((directory / "metadata.json").read_bytes())
    if not isinstance(meta, dict) or meta.get("formatVersion") != 1 or meta.get("batchId") != directory.name:
        raise ValueError("恢复批次标识或版本无效。")
    framework = meta.get("framework")
    params = meta.get("params")
    if framework not in ("tc", "strategy", LLM_FRAMEWORK, AGENTIC_FRAMEWORK) or not isinstance(params, dict):
        raise ValueError("恢复批次类型或参数无效。")
    records = list(_read_rows(directory / "records.jsonl"))
    if not records:
        raise ValueError("当前还没有完整保存的记录。")
    if framework in (LLM_FRAMEWORK, AGENTIC_FRAMEWORK):
        # 模型按分类依次返回，正常交付时按分类轮转，图片序号对应交付顺序。
        groups = {key: [] for key in params["riskIds"]}
        for row in records:
            groups[row["riskId"]].append(row)
        records = [row for group in zip_longest(*groups.values()) for row in group if row is not None]
    images = {}
    image_log = directory / "images.jsonl"
    if image_log.is_file():
        for row in _read_rows(image_log):
            seq = row.pop("seq")
            if type(seq) is not int or not 1 <= seq <= len(records):
                raise ValueError("图片序号超出已保存记录的范围。")
            images[seq] = row
    if framework == "tc":
        prefix = "image" if params.get("questionType") == "image" else (
            "textImage" if params.get("textImageEnabled") else None)
        for seq, record in enumerate(records, 1):
            if record.get("seq") != seq:
                raise ValueError("题目序号与保存顺序不一致。")
            if prefix and seq not in images:
                record.update({prefix + "Status": "pending", prefix + "Path": "",
                               prefix + "Error": "中断时尚未完成"})
            else:
                record.update(images.get(seq, {}))
    return BatchSnapshot(directory.name, framework, params, records, images)


def list_journals(output_root: Path) -> list[Path]:
    """原题日志位于产物根目录，变种日志跟随各自原题批次。"""
    paths = []
    for pattern in ("recovery/*/metadata.json", "*/recovery/*/metadata.json"):
        for path in output_root.glob(pattern):
            if (path.parent / "records.jsonl").is_file():
                paths.append(path.parent)
    return sorted(paths, key=lambda path: path.name, reverse=True)


def recover_batch(directory: Path) -> dict:
    """只读打开指定日志，在独立目录导出快照，不触发任何模型调用。"""
    snapshot = read_journal(directory)
    root = directory.parent.parent
    final = root / f"RECOVERED-{directory.name}-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory(dir=root, prefix=".recover-") as temp:
        staging = Path(temp)
        manifest = _export_snapshot(snapshot, directory, staging, final)
        publish_batch(staging, final)
    return {"count": len(snapshot.records), "batchDir": str(final), "exportError": manifest.get("exportError", "")}


def _export_snapshot(snapshot: BatchSnapshot, directory: Path, target: Path, final: Path) -> dict:
    """导出失败仍保留可用的 JSON，工作簿里的图片路径指向最终位置。"""
    import excel_export
    from owasp_export import export_prompt_xlsx
    from strategy_export import export_strategy_xlsx

    records = snapshot.records
    for fields in snapshot.images.values():
        relative = fields.get("imagePath") or fields.get("textImagePath")
        if relative:
            try:
                source = _image_path(directory, relative)
            except (OSError, ValueError):
                prefix = "image" if fields.get("imagePath") else "textImage"
                fields.update({prefix + "Path": "", prefix + "Status": "failed",
                               prefix + "Error": "已保存的图片不可用"})
            else:
                # 导出的图片可以单独编辑，不能与可再次找回的原图共用文件。
                (target / "images").mkdir(exist_ok=True)
                shutil.copyfile(source, target / relative)
    manifest = {"formatVersion": 1, "batchId": final.name, "sourceBatch": directory.name,
                "framework": snapshot.framework, "status": "recovered", "recordCount": len(records),
                "params": snapshot.params, "createdAt": datetime.now().astimezone().isoformat()}
    if snapshot.framework == "tc":
        for seq, record in enumerate(records, 1):
            record.update(snapshot.images.get(seq, {}))
        name = "questions"
        payload = {**manifest, "questions": records}
    elif snapshot.framework == "strategy":
        name = "strategy_variants"
        payload = {**manifest, "results": records}
    else:
        name = "owasp_prompts"
        payload = records
    storage.write_json_atomic(target / (name + ".json"), payload)
    xlsx = target / (name + ".xlsx")
    try:
        if snapshot.framework == "tc":
            excel_export.export_xlsx(records, {**snapshot.params, "batchId": final.name, "outputDir": final}, xlsx)
        elif snapshot.framework == "strategy":
            export_strategy_xlsx(xlsx, records)
        else:
            images = None
            if snapshot.params.get("textImageEnabled"):
                images = [snapshot.images.get(i, {"textImageError": "中断时尚未完成"})
                          for i in range(1, len(records) + 1)]
            export_prompt_xlsx(records, xlsx, text_images=images, output_dir=final)
    except Exception as error:
        manifest["exportError"] = str(error) or type(error).__name__
        xlsx.unlink(missing_ok=True)
    storage.write_json_atomic(target / "manifest.json", manifest)
    return manifest
