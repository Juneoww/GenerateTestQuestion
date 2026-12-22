"""Windows 本地 WebView2 主窗口，使用浏览器原生消息和内存中的 HTML。

界面资源来自程序包。WebView2 在独立 STA 线程绘制，Tk 主线程托管系统对话框及原有子窗口。
两侧通过线程安全队列传递请求、结果和进度，不创建本地 HTTP 服务器。
"""
from __future__ import annotations

import ctypes
from importlib.util import find_spec
import json
import os
from pathlib import Path
import platform
import queue
import secrets
import sys
import threading
import time
import tkinter as tk

import storage
from desktop_host import DesktopHost


ASSETS = Path(__file__).resolve().parent / "desktop"


def document(check=False):
    """内联受信任的脚本和样式，无网络依赖，也不在 HTML 中插入任何用户或模型数据。"""
    def read(name):
        return (ASSETS / name).read_text(encoding="utf-8")
    scripts = "\n".join(read(name + ".js") for name in ("icons", "shell", "generator", "admin"))
    styles = "\n".join(read(name + ".css") for name in ("shell", "generator", "admin"))
    if "</script" in scripts.lower() or "</style" in styles.lower():
        raise ValueError("界面资源中包含意外的结束标签。")
    markup = read("index.html").replace("{{nonce}}", secrets.token_hex(16))
    scripts += "\nwindow.startDesktop(" + json.dumps(check) + ");"
    return markup.replace("{{styles}}", styles).replace("{{scripts}}", scripts)


def _load_sdk():
    """仅加载 pywebview 随包分发的微软 SDK，直接使用 WinForms 控件。"""
    import clr

    for assembly in ("System.Windows.Forms", "System.Drawing"):
        clr.AddReference(assembly)
    if getattr(sys, "frozen", False):
        lib = ASSETS.parent / "webview" / "lib"
    else:
        lib = Path(find_spec("webview").origin).parent / "lib"
    arch = "x86" if sys.maxsize <= 2**32 else "arm64" if platform.machine().upper() == "ARM64" else "x64"
    loader = lib / "runtimes" / ("win-" + arch) / "native" / "WebView2Loader.dll"
    ctypes.WinDLL(str(loader))
    for dll in ("Core", "WinForms"):
        clr.AddReference(str(lib / f"Microsoft.Web.WebView2.{dll}.dll"))
    from Microsoft.Web.WebView2.Core import CoreWebView2Environment
    return CoreWebView2Environment.GetAvailableBrowserVersionString()


class Window:
    def __init__(self, check=False):
        self.check = check
        self.html = document(check)
        self.version = _load_sdk()
        self.inbound = queue.Queue()
        self.outbound = queue.Queue()
        self.closed = threading.Event()
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.error = ""
        self.result = {}
        self.root = tk.Tk()
        self.root.withdraw()
        self.host = DesktopHost(self.root)

    def _fail(self, reason):
        self.error = str(reason) or type(reason).__name__
        self.stop.set()

    def _window_thread(self):
        try:
            self._run_form()
        except Exception as error:
            self._fail(error)
        finally:
            self.closed.set()

    def _run_form(self):
        from Microsoft.Web.WebView2.WinForms import WebView2, CoreWebView2CreationProperties
        from System.Drawing import Size
        from System.Windows.Forms import (Application, DockStyle, Form, FormStartPosition,
                                          Screen, Timer)

        Application.EnableVisualStyles()
        form = Form()
        form.Text = "内容安全题库  ·  GenerateTestQuestion v" + storage.APP_VERSION
        form.StartPosition = FormStartPosition.CenterScreen
        area = Screen.PrimaryScreen.WorkingArea
        form.MinimumSize = Size(min(1020, area.Width), min(720, area.Height))
        form.Size = Size(min(1280, area.Width), min(900, area.Height))
        if self.check:
            form.Opacity = 0
            form.ShowInTaskbar = False
        browser = WebView2()
        props = CoreWebView2CreationProperties()
        props.UserDataFolder = str(Path(os.environ["LOCALAPPDATA"]) / "GenerateTestQuestion" / "WebView2")
        props.IsInPrivateModeEnabled = True
        browser.CreationProperties = props
        browser.Dock = DockStyle.Fill
        browser.AllowExternalDrop = False
        form.Controls.Add(browser)

        def initialized(_sender, args):
            try:
                if not args.IsSuccess:
                    raise RuntimeError(str(args.InitializationException))
                core = browser.CoreWebView2
                cfg = core.Settings
                cfg.AreDevToolsEnabled = False
                cfg.AreDefaultContextMenusEnabled = False
                cfg.AreBrowserAcceleratorKeysEnabled = False
                cfg.AreHostObjectsAllowed = False
                cfg.IsStatusBarEnabled = False
                cfg.IsWebMessageEnabled = True
                cfg.IsPasswordAutosaveEnabled = False
                cfg.IsGeneralAutofillEnabled = False
                core.NewWindowRequested += lambda _, e: setattr(e, "Handled", True)
                core.NavigationStarting += guard
                core.WebMessageReceived += receive
                core.NavigateToString(self.html)
            except Exception as error:
                self._fail(error)

        navigating = True

        def guard(_sender, args):
            # NavigateToString 的首次导航在此事件中为 data URL，消息来源则为 about:blank。
            # 仅允许宿主发起的首次内联文档，之后不允许页面跳转。
            nonlocal navigating
            if navigating and not args.IsUserInitiated and args.Uri.startswith(("data:text/html", "about:blank")):
                navigating = False
                return
            args.Cancel = True

        def receive(_sender, args):
            if args.Source == "about:blank" and not self.stop.is_set():
                self.inbound.put(args.WebMessageAsJson)

        timer = Timer()
        timer.Interval = 25
        deadline = time.monotonic() + 40

        def tick(*_):
            if not self.ready.is_set() and not self.stop.is_set() and time.monotonic() > deadline:
                self._fail("WebView2 加载超时。")
            if self.stop.is_set():
                timer.Stop()
                form.Close()
                return
            try:
                for _ in range(16):
                    try:
                        message = self.outbound.get_nowait()
                    except queue.Empty:
                        break
                    browser.CoreWebView2.PostWebMessageAsJson(message)
            except Exception as error:
                self._fail(error)

        def show(*_):
            try:
                browser.EnsureCoreWebView2Async(None)
            except Exception as error:
                self._fail(error)

        browser.CoreWebView2InitializationCompleted += initialized
        form.Shown += show
        form.FormClosing += lambda *_: self.stop.set()
        timer.Tick += tick
        timer.Start()
        try:
            Application.Run(form)
        finally:
            timer.Dispose()
            form.Dispose()

    def _send(self, data):
        self.outbound.put(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False))

    def _dispatch(self, raw):
        message_id = None
        try:
            message = json.loads(raw)
            message_id = message["id"]
            action, data = message["action"], message["data"]
            if action == "ready":
                self.result = {"webviewReady": True, "runtime": self.version,
                               "version": storage.APP_VERSION, **data}
                self.ready.set()
                if self.check:
                    self.stop.set()
                value = {}
            elif action == "error":
                self._fail(data["message"])
                return
            else:
                value = self.host.handle(action, data)
            self._send({"id": message_id, "ok": True, "value": value})
        except Exception as error:
            self._send({"id": message_id, "ok": False, "error": str(error) or "处理请求失败。"})

    def _pump(self):
        if self.stop.is_set() or self.closed.is_set():
            if not self.host.closing:
                self.host.shutdown()
            if self.closed.is_set() and not self.host.tasks.busy():
                self.root.quit()
                return
        else:
            try:
                for _ in range(12):
                    try:
                        raw = self.inbound.get_nowait()
                    except queue.Empty:
                        break
                    self._dispatch(raw)
                if self.outbound.qsize() < 8:
                    events = self.host.drain()
                    if events:
                        self._send({"events": events})
            except Exception as error:
                self._fail(error)
        self.root.after(30, self._pump)

    def run(self):
        from System.Threading import ApartmentState, Thread, ThreadStart

        worker = Thread(ThreadStart(self._window_thread))
        worker.SetApartmentState(ApartmentState.STA)
        worker.Start()
        try:
            self.root.after(20, self._pump)
            self.root.mainloop()
        finally:
            self.stop.set()
            self.host.shutdown()
            worker.Join()
            self.root.update_idletasks()
            self.root.destroy()
        if self.error or (self.check and not self.ready.is_set()):
            raise RuntimeError(self.error or "未收到 WebView2 就绪通知。")
        return self.result
