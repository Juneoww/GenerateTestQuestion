# -*- mode: python ; coding: utf-8 -*-
# 功能：构建含 TC260 爬虫与 OWASP 工作区的 Windows 单文件界面程序。
# 输入：应用源码、内置目录，以及 Scrapling/BrowserForge 运行时依赖资源。
# 输出：dist/GenerateTestQuestion.exe；用法：pyinstaller --noconfirm GenerateTestQuestion.spec。
from importlib.util import find_spec
from pathlib import Path
import platform
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

sys.path.insert(0, SPECPATH)
from storage import APP_VERSION

_parts = [int(p) for p in APP_VERSION.split('.')]
_numvers = tuple((_parts + [0, 0, 0, 0])[:4])
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_numvers, prodvers=_numvers),
    kids=[
        StringFileInfo([
            StringTable('080404b0', [
                StringStruct('FileDescription', 'GenerateTestQuestion'),
                StringStruct('FileVersion', APP_VERSION),
                StringStruct('ProductName', 'GenerateTestQuestion'),
                StringStruct('ProductVersion', APP_VERSION),
                StringStruct('OriginalFilename', 'GenerateTestQuestion.exe'),
            ]),
        ]),
        VarFileInfo([VarStruct('Translation', [2052, 1200])]),
    ],
)

datas = [('data/sources.json', 'data'), ('data/risk_catalog.json', 'data'),
         ('assets/fonts/NotoSansSC-VF.ttf', 'assets/fonts'),
         ('assets/fonts/OFL.txt', 'assets/fonts'), ('assets/fonts/NOTICE.txt', 'assets/fonts'),
         ('THIRD_PARTY_NOTICES.md', '.')]
# SDK 仅使用与当前平台相符的原生加载器及两个托管程序集，运行时由 Windows 提供。
arch = "x86" if sys.maxsize <= 2**32 else "arm64" if platform.machine().upper() == "ARM64" else "x64"
sdk = Path(find_spec("webview").origin).parent / "lib"
native = Path("runtimes") / ("win-" + arch) / "native"
datas += [(str(sdk / ("Microsoft.Web.WebView2." + name + ".dll")), "webview/lib")
          for name in ("Core", "WinForms")]
datas += [(str(sdk / native / "WebView2Loader.dll"), "webview/lib/" + native.as_posix())]
datas += [("desktop/" + name, "desktop") for name in (
    "index.html", "icons.js", "shell.js", "shell.css", "generator.js", "generator.css", "admin.js", "admin.css")]
# BrowserForge 在首次生成请求头时会从此依赖包读取网络定义和辅助数据。
datas += collect_data_files('apify_fingerprint_datapoints')
binaries = []
hiddenimports = []
tmp_ret = collect_all('scrapling')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='GenerateTestQuestion',
    version=version_info,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
