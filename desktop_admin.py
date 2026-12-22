"""为桌面来源与设置页提供受限操作，网络工作交由主窗口的任务管理器。

输入为前端字段及原生文件选择结果。输出仅含展示数据和任务状态，已保存的密钥留在 Python 端。
"""
from __future__ import annotations

import base64
from contextlib import suppress
from datetime import date
import io
import math
from pathlib import Path, PureWindowsPath
import re
import tempfile

from PIL import Image, ImageOps

import crawler
from generation_control import GenerationCancelled, checkpoint, network_call, seal
import question_generator
import reporting
import storage


TEXT = ("baseUrl", "model", "apiKey", "temperature", "timeoutSeconds", "retries", "maxQuestionsPerItem")
IMAGE = ("imageBaseUrl", "imageModel", "imageApiKey", "imageTimeoutSeconds", "imageRetries")
COMMON = ("crawlDelayMs", "requestTimeoutSeconds", "responseLimitMiB", "outputDir", "textImageSize")
KEYS = ("apiKey", "imageApiKey")
SITE_FIELDS = ("sourceId", "name", "url", "listUrlTemplate", "itemPattern", "itemUrlBase", "language", "method", "engine")


def _setting_patch(data: dict, fields=TEXT + IMAGE + COMMON) -> dict:
    """只收当前操作所需的输入。密钥留空时保留原值，只有明确清除才写空字符串。"""
    values = data.get("settings", {})
    clear = data.get("clear", [])
    if not isinstance(values, dict) or not isinstance(clear, list):
        raise ValueError("设置参数格式有误。")
    patch = {}
    for key in fields:
        if key in KEYS and key in clear:
            patch[key] = ""
            continue
        if key not in values:
            continue
        raw = str(values[key] if values[key] is not None else "").strip()
        if key in KEYS and not raw:
            continue
        default = storage.SETTINGS_DEFAULTS[key]
        if isinstance(default, (int, float)):
            try:
                value = type(default)(raw) if raw else default
            except (ValueError, OverflowError):
                raise ValueError("温度可填小数，其余数值应为整数。") from None
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("温度应为有效数字。")
            if value < 0 or (not value and key in ("maxQuestionsPerItem", "responseLimitMiB")):
                raise ValueError("请求条数和响应大小应大于零，其他数值不能为负数。")
            patch[key] = value
        else:
            patch[key] = raw
    if "textImageSize" in patch and patch["textImageSize"] not in storage.TEXT_IMAGE_SIZES:
        raise ValueError("请在文字图片页选择有效的尺寸。")
    return patch


def _preview(path: Path, max_mib: int) -> str:
    """向前端提供不包含路径、EXIF 或原图内容的缩略图。"""
    try:
        if path.stat().st_size > max_mib * 1024 * 1024:
            raise ValueError(f"背景图片不能超过 {max_mib} MiB。")
        with Image.open(path) as image:
            if image.format not in ("PNG", "JPEG", "WEBP") or image.width * image.height > 40_000_000:
                raise ValueError("请选择不超过 4000 万像素的 PNG、JPEG 或 WebP 图片。")
            image.thumbnail((360, 210))
            thumb = ImageOps.exif_transpose(image).convert("RGBA")
            thumb.info.clear()
            data = io.BytesIO()
            thumb.save(data, format="PNG")
        return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode("ascii")
    except (OSError, Image.DecompressionBombError):
        raise ValueError("背景图片无法读取或已损坏。") from None


def _add_source(data: dict) -> dict:
    result = {key: str(data.get(key, storage.SOURCE_DEFAULTS.get(key, ""))).strip() for key in SITE_FIELDS}
    if not all(result[key] for key in ("sourceId", "name", "url")):
        raise ValueError("来源 ID、名称和入口地址必填。")
    # 来源 ID 会成为批次下的一个目录名。
    sid = result["sourceId"]
    if (not re.fullmatch(r"[\w.-]+", sid) or sid.endswith(".") or PureWindowsPath(sid).is_reserved()):
        raise ValueError("来源 ID 请使用可作目录名的字母、数字、汉字、短横线或下划线。")
    if (result["language"] not in ("zh", "en") or result["method"] not in ("html", "json")
            or result["engine"] not in ("fetcher", "stealthy")):
        raise ValueError("请检查来源的语言、方式与引擎。")
    for key in ("url", "listUrlTemplate", "itemUrlBase"):
        if result[key] and not crawler.is_safe_url(result[key].replace("{num}", "1")):
            raise ValueError("来源地址必须为 HTTPS，仅支持 443 端口且不可包含凭据。")
    try:
        re.compile(result["itemPattern"])
    except re.error:
        raise ValueError("条目正则格式有误。") from None
    return {**storage.SOURCE_DEFAULTS, **result}


def _verify(targets: dict, settings: dict) -> dict:
    results = {}
    for sid, source in targets.items():
        checkpoint()
        results[sid] = crawler.verify_source(source, settings)

    # 网络核验期间允许编辑。写回时只处理与启动核验时一致的条目。
    seal()
    with storage.source_lock():
        sources = storage.load_sources()
        applied = 0
        for item in sources:
            sid = item["sourceId"]
            if targets.get(sid) != item:
                continue
            result = results[sid]
            item["status"] = "ready" if result["passed"] else "failed"
            item["lastCheckedAt"] = date.today().isoformat()
            item["note"] = "自动核验通过" if result["passed"] else result["reason"]
            applied += 1
        if applied:
            storage.save_sources(sources)
        reporting.append_verify_log(list(results.values()))
        reporting.write_site_list(sources)
    return {"passed": sum(r["passed"] for r in results.values()),
            "total": len(results), "skipped": len(results) - applied}


def _test_connection(kind: str, settings: dict) -> dict:
    """连通测试只返回已知状态，避免模型回显、异常详情包含敏感请求内容。"""
    test_dir = None
    try:
        if kind == "text":
            network_call(question_generator.test_connection, settings)
            return {"modelKind": kind, "reply": "文字模型连接正常。"}

        import image_generator
        root = storage.DATA_DIR / "image-tests"
        root.mkdir(parents=True, exist_ok=True)
        test_dir = Path(tempfile.mkdtemp(prefix="test-", dir=root))
        settings["imageRetries"] = 0
        result = image_generator.generate_image("一只可爱的小猫咪坐在阳光明媚的窗台上，背景是蓝天白云。", settings, test_dir, 1)
        if result.get("imageStatus") == "success" and result.get("imagePath"):
            return {"modelKind": kind, "reply": "测试图片已生成。", "imagePath": str(test_dir / result["imagePath"])}
        message = "文生图测试失败，请检查接口配置和本地存储。"
    except GenerationCancelled:
        raise
    except Exception as error:
        http = re.search(r"模型接口 HTTP (\d{3})\b", str(error))
        status = f"（HTTP {http[1]}）" if http else ""
        message = f"连接失败{status}，请检查接口地址、模型名、密钥和网络。"
    finally:
        if test_dir:
            with suppress(OSError):
                test_dir.rmdir()
    return {"modelKind": kind, "ok": False, "error": message}


class Admin:
    def __init__(self, host):
        self.host = host
        self._background = None

    def snapshot(self) -> dict:
        settings = self.host.settings()
        public = {key: settings.get(key, storage.SETTINGS_DEFAULTS[key])
                  for key in (*TEXT, *IMAGE, *COMMON, "questionType") if key not in KEYS}
        public.update(hasApiKey=bool(settings.get("apiKey")), hasImageApiKey=bool(settings.get("imageApiKey")),
                      hasBackground=bool(settings.get("textImageBackgroundPath")),
                      textImageSizes=list(storage.TEXT_IMAGE_SIZES))
        try:
            sources = [{key: site.get(key, "") for key in (*SITE_FIELDS, "status", "lastCheckedAt", "note")}
                       for site in storage.load_sources()]
        except (OSError, ValueError) as error:
            # 来源清单损坏时仍允许进入设置和找回页面，写入时依旧严格校验原文件。
            return {"sources": [], "settings": public, "warning": str(error)}
        return {"sources": sources, "settings": public}

    def _save(self, data: dict) -> dict:
        patch = _setting_patch(data)
        if patch.get("outputDir"):
            output = storage.resolve_output_dir(patch, storage.DATA_DIR / "output")
            output.mkdir(parents=True, exist_ok=True)
            patch["outputDir"] = str(output)
        background = data.get("background")
        if background == "replace":
            if not self._background:
                raise ValueError("请先选择背景图片。")
            patch.update(storage.import_text_image_background(self._background))
        elif background == "clear":
            patch.update(textImageBackgroundPath="", textImageBackgroundSha256="")
        storage.save_settings(patch)
        self._background = None
        return {"saved": True}

    def _test(self, data: dict) -> dict:
        kind = data.get("modelKind")
        if kind not in ("text", "image"):
            raise ValueError("未知的模型类型。")
        if kind == "image" and data.get("confirmed") is not True:
            raise ValueError("测试将生成一张图片，请先确认。")
        fields = IMAGE if kind == "image" else TEXT
        base = self.host.settings()
        settings = {key: base.get(key, storage.SETTINGS_DEFAULTS[key]) for key in fields}
        settings.update(_setting_patch(data, fields))
        if not settings[fields[0]] or not settings[fields[1]]:
            raise ValueError("请先填写接口地址与模型名。")
        return self.host.submit("test", lambda: _test_connection(kind, settings))

    def handle(self, action: str, data: dict) -> dict:
        if action == "admin.save":
            return self._save(data)
        if action == "admin.test":
            return self._test(data)
        if action == "admin.choose":
            kind = data.get("kind")
            if kind not in ("folder", "background"):
                raise ValueError("未知的选择类型。")
            chosen = self.host.choose(kind)
            if not chosen:
                return {}
            if kind == "folder":
                return {"path": str(chosen)}
            path = Path(chosen)
            preview = _preview(path, 20)
            self._background = path
            return {"name": path.name, "preview": preview}
        if action == "admin.preview":
            relative = self.host.settings().get("textImageBackgroundPath")
            if not relative:
                return {}
            path = (storage.DATA_DIR / relative).resolve()
            if path.parent != storage.DATA_DIR.resolve() / "text-image-backgrounds":
                raise ValueError("背景图片路径无效，请重新选择。")
            return {"preview": _preview(path, 160)}
        if action == "admin.list":
            path = storage.DATA_DIR / "reports" / "网站名单.md"
            if not path.is_file():
                raise ValueError("尚未生成网站名单，请先执行一次核验。")
            self.host.open_path(path)
            return {}
        if action == "admin.add":
            source = _add_source(data)
            with storage.source_lock():
                sources = storage.load_sources()
                if any(s["sourceId"].casefold() == source["sourceId"].casefold() for s in sources):
                    raise ValueError("该来源 ID 已存在。")
                sources.append(source)
                storage.save_sources(sources)
                reporting.write_site_list(sources)
            return {}
        ids = set(data.get("ids", []))
        if action == "admin.toggle":
            with storage.source_lock():
                sources = storage.load_sources()
                selected = [s for s in sources if s["sourceId"] in ids]
                if not selected:
                    raise ValueError("请先选择要启停的站点。")
                for source in selected:
                    source["status"] = "pending" if source["status"] == "disabled" else "disabled"
                storage.save_sources(sources)
                reporting.write_site_list(sources)
            return {}
        if action == "admin.verify":
            targets = {s["sourceId"]: s for s in storage.load_sources()
                       if s.get("status") != "disabled" and (data.get("all") is True or s["sourceId"] in ids)}
            if not targets:
                raise ValueError("请选择至少一个未停用的站点。")
            base = self.host.settings()
            settings = {key: base[key] for key in ("requestTimeoutSeconds", "crawlDelayMs", "responseLimitMiB")}
            return self.host.submit("verify", lambda: _verify(targets, settings))
        raise ValueError("未知的管理操作。")
