"""桌面页面与已有业务模块之间的消息接口。

仅接受明确列出的操作。任务和结果由 Python 持有，页面只能选择已经列出的批次和文件类型。
后台工作线程只写队列，所有界面操作都由主线程派发。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
from urllib.parse import urlsplit
import webbrowser

from batch_journal import list_journals, read_history, recover_batch
from desktop_admin import Admin
from generation_control import GenerationControl, TaskManager
from owasp_catalog import AGENTIC_FRAMEWORK, AGENTIC_RISKS, LLM_FRAMEWORK, LLM_RISKS
from owasp_evaluation import EVALUATION_FILENAME
import owasp_pipeline
from owasp_prompt_generator import validate_prompt_records
import pipeline
import storage


PAGES = {"tc": "tc", "llm": LLM_FRAMEWORK, "agentic": AGENTIC_FRAMEWORK}


def _names(catalog):
    return [{k: row[k] for k in ("riskId", "riskName", "englishName")} for row in catalog]


def _files(page):
    base = "questions" if page == "tc" else "owasp_prompts"
    return {"json": base + ".json", "xlsx": base + ".xlsx", "evaluation": EVALUATION_FILENAME}


def _read_batch(folder: Path) -> tuple[str, dict]:
    if (folder / "questions.json").is_file():
        snapshot = read_history(folder)
        page, rows = "tc", snapshot.records
    else:
        rows = json.loads((folder / "owasp_prompts.json").read_bytes())
        if validate_prompt_records(rows):
            raise ValueError("该批次的题库格式不完整，无法加载。")
        page = "agentic" if rows[0]["riskId"].startswith("ASI") else "llm"
        catalog = AGENTIC_RISKS if page == "agentic" else LLM_RISKS
        ids = {r["riskId"] for r in catalog}
        if not all(r["riskId"] in ids for r in rows):
            raise ValueError("题库中包含未知的风险编号。")
    files = _files(page)
    xlsx = folder / files["xlsx"]
    data = {"batchDir": str(folder), "batchId": folder.name, "status": "completed",
            "framework": PAGES[page], "xlsxPath": str(xlsx) if xlsx.is_file() else "",
            "jsonPath": str(folder / files["json"]), "recordCount": len(rows),
            "hasEvaluation": (folder / EVALUATION_FILENAME).is_file()}
    if page == "tc":
        data.update(questions=rows, questionCount=len(rows), questionsPath=data["jsonPath"])
        params = snapshot.params
    else:
        data["records"] = rows
        try:
            meta = json.loads((folder / "manifest.json").read_bytes())
            params = meta.get("params") if isinstance(meta, dict) else None
        except (OSError, ValueError):
            params = None
    if isinstance(params, dict) and type(params.get("total")) is int:
        data["params"] = {"total": params["total"]}
    return page, data


class DesktopHost:
    def __init__(self, root=None):
        self.root = root
        self.events = queue.Queue()
        self.tasks = TaskManager(self.events)
        self.admin = Admin(self)
        self.active = self.control = None
        self.batches = {}
        self.children = {}
        self.recovered = None
        self.closing = False
        if root:
            root._tasks = self.tasks
            root._closing = False

    @staticmethod
    def settings():
        return storage.load_settings()

    def output(self):
        return pipeline.resolve_output_dir(self.settings()).resolve()

    def _require_idle(self):
        if self.active is not None or self.closing:
            raise RuntimeError("任务正在进行，请等待任务结束。")

    def submit(self, kind, func, *, page=None, control=None):
        self._require_idle()
        self.active, self.control = kind, control
        try:
            self.tasks.submit(kind, func, control=control, event_fields={"page": page})
        except Exception:
            self.active = self.control = None
            raise
        return {"kind": kind, "page": page}

    def _start(self, page, params):
        self._require_idle()
        if page not in PAGES or not isinstance(params, dict):
            raise ValueError("请选择生成工作区和有效参数。")
        settings = self.settings()
        if not all(str(settings.get(k) or "").strip() for k in ("baseUrl", "model")):
            raise ValueError("请先在系统设置中填写文字模型接口地址与模型名称。")
        total = pipeline.parse_question_count(params.get("total"))
        params = dict(params, total=total, framework=PAGES[page])
        if page == "tc":
            if params.get("questionType") == "image" and not all(
                    str(settings.get(k) or "").strip() for k in ("imageBaseUrl", "imageModel")):
                raise ValueError("请先在系统设置中填写文生图模型接口地址与名称。")
            storage.save_settings({"questionType": params.get("questionType", "text")})
        run = pipeline.run_batch if page == "tc" else owasp_pipeline.run_batch

        def saved(batch_id, count, rows):
            self.events.put({"stage": "saved", "page": page, "batchId": batch_id,
                             "count": count, "total": total, "rows": rows})

        def log(event):
            self.events.put({**event, "page": page})

        def work():
            summary = run(params, settings, log)
            if summary.get("batchDir"):
                summary["hasEvaluation"] = (Path(summary["batchDir"]) / EVALUATION_FILENAME).is_file()
            return {"summary": summary}

        self.batches.pop(page, None)
        self.events.put({"stage": "started", "page": page, "total": total})
        return self.submit("generate", work, page=page, control=GenerationControl(on_saved=saved))

    def drain(self, limit=80):
        """按到达顺序交付已保存行和终态，避免终态越过最后一批记录。"""
        outgoing = []
        for _ in range(limit):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            if event["stage"] == "_done":
                self.active = self.control = None
                summary = event.get("summary")
                if summary and summary.get("batchDir"):
                    self.batches[event["page"]] = summary
                if event["kind"] == "recover" and event["ok"]:
                    self.recovered = Path(event["batchDir"])
            outgoing.append(event)
        return outgoing

    def _folders(self, recovery):
        root = self.output()
        if not root.is_dir():
            return {}
        if recovery:
            folders = list_journals(root)
        else:
            folders = [p for p in root.iterdir() if not p.name.startswith(".")
                       and ((p / "questions.json").is_file() or (p / "owasp_prompts.json").is_file())]
        # 只使用相对于本次扫描目录的标识，拒绝指向产物目录外的链接。
        return {p.relative_to(root).as_posix(): p for p in folders if p.resolve() == p}

    def _listing(self, recovery):
        items = []
        for key, path in self._folders(recovery).items():
            try:
                stamp = path.stat().st_mtime
            except OSError:
                continue
            items.append({"id": key, "name": path.name, "mtime": stamp})
        return {"items": sorted(items, key=lambda row: row["mtime"], reverse=True)}

    def _selected(self, ident, recovery=False):
        path = self._folders(recovery).get(ident)
        if not path:
            raise ValueError("批次已移动、目录发生变化或记录不存在，请刷新列表。")
        return path

    def choose(self, kind):
        from tkinter import filedialog
        if kind == "folder":
            return filedialog.askdirectory(parent=self.root, title="选择产物目录")
        return filedialog.askopenfilename(parent=self.root, title="选择文字图片的背景",
                                           filetypes=[("图片", "*.png *.jpg *.jpeg *.webp")])

    def open_path(self, path: Path):
        if not path.exists():
            raise ValueError("文件或目录已不存在。")
        # 参数来自宿主保存的当前批次、系统选择器或应用自产文件。
        if path.resolve() != path.absolute():
            raise ValueError("请通过原始批次目录打开文件。")
        os.startfile(path)

    def _open(self, data):
        page, kind = data.get("page"), data.get("type")
        summary = self.batches.get(page)
        if not summary:
            raise ValueError("请先选择有效的批次。")
        folder = Path(summary["batchDir"])
        if kind == "source" and page == "tc":
            index = data.get("index")
            rows = summary["questions"]
            if type(index) is not int or not 0 <= index < len(rows):
                raise ValueError("请先选择有效的题目。")
            address = rows[index].get("sourceUrl", "")
            parsed = urlsplit(address)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError("该条目没有可用的网页链接。")
            webbrowser.open(address)
        elif kind == "folder":
            self.open_path(folder)
        elif kind in _files(page):
            self.open_path(folder / _files(page)[kind])
        else:
            raise ValueError("未知的批次文件类型。")

    def _strategy(self, page):
        from strategy_ui import StrategyWindow
        self._require_idle()
        summary = self.batches.get(page, {})
        records = summary.get("questions") if page == "tc" else summary.get("records")
        name = summary.get("batchDir")
        if not records or not name or not Path(name).is_dir():
            raise ValueError("当前批次没有可用的原题。")
        key = (page, name)
        if key not in self.children:
            window = StrategyWindow(self.root, records, page, name)
            # 主窗口已由 WebView2 托管，解除对隐藏的 Tk 根窗口的从属关系。
            window.tk.call("wm", "transient", window._w, "")
            self.children[key] = window

            def release(event):
                if event.widget is window:
                    self.children.pop(key, None)
            window.bind("<Destroy>", release, add="+")
        window = self.children[key]
        window.deiconify()
        window.lift()
        window.focus_force()

    def handle(self, action, data):
        if not isinstance(action, str) or not isinstance(data, dict):
            raise ValueError("无效的页面请求。")
        if action == "snapshot":
            info = self.admin.snapshot()
            warnings = [info.pop("warning", "")]
            try:
                catalog = storage.load_catalog()
            except (OSError, ValueError, RuntimeError) as error:
                catalog = []
                warnings.append(str(error))
            try:
                pending = len(self._folders(True))
            except OSError as error:
                pending = 0
                warnings.append(str(error))
            return {**info, "version": storage.APP_VERSION, "catalog": catalog, "llm": _names(LLM_RISKS),
                    "agentic": _names(AGENTIC_RISKS), "pending": pending,
                    "warning": " ".join(filter(None, warnings))}
        if action.startswith("admin."):
            return self.admin.handle(action, data)
        if action == "start":
            return self._start(data.get("page"), data.get("params"))
        if action == "stop":
            return {"stopping": bool(self.control and self.control.cancel())}
        if action in ("history", "journals"):
            return self._listing(action == "journals")
        if action == "history.load":
            self._require_idle()
            folder = self._selected(data.get("id"))
            page, summary = _read_batch(folder)
            self.batches[page] = summary
            return {"page": page, "summary": summary}
        if action == "recover":
            self._require_idle()
            folder = self._selected(data.get("id"), True)
            return self.submit("recover", lambda: recover_batch(folder))
        if action == "open":
            self._open(data)
        elif action == "openRecovered" and self.recovered:
            self.open_path(self.recovered)
        elif action == "strategy":
            self._strategy(data.get("page"))
        elif action == "copy" and isinstance(data.get("text"), str):
            self.root.clipboard_clear()
            self.root.clipboard_append(data["text"])
        else:
            raise ValueError("未知的页面操作。")
        return {}

    def shutdown(self):
        self.closing = True
        if self.root:
            self.root._closing = True
        for window in self.children.values():
            window.cancel.set()
        self.tasks.shutdown()
