# -*- mode: python ; coding: utf-8 -*-
"""魔法骑士挂机助手 · PyInstaller 极简单文件打包配置（纯 Python CDP，无 Playwright/Node.js）"""
from PyInstaller.utils.hooks import collect_data_files

datas = [("game_data/icon.ico", "game_data"), ("game_data/logo.png", "game_data"), ("game_data/icons", "game_data/icons"), ("web", "web")] + collect_data_files("webview")
hiddenimports = [
    "cdp_browser",
    "injected_js",
    "qr_login",
    "notifier",
    "douyu_sign",
    "qmx_redbag",
    "storage",
    "strategy",
    "webview", "webview.platforms", "webview.platforms.winforms", "webview.platforms.edgechromium",
    "clr_loader", "clr_loader.ffi", "clr_loader.netfx", "clr_loader.coreclr", "clr_loader.util",
    "pythonnet", "clr", "bottle", "proxy_tools",
]

a = Analysis(
    ["desktop_app.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "playwright", "greenlet", "cryptography", "PIL", "Pillow",
        "matplotlib", "numpy", "pandas", "scipy", "pytest",
        "IPython", "notebook", "tkinter", "_tkinter", "tkinter.test", "unittest", "pydoc", "doctest",
        "difflib", "ftplib", "imaplib", "poplib", "smtplib", "telnetlib",
        "xmlrpc", "lib2to3", "ensurepip", "venv", "pip", "setuptools",
        "pkg_resources", "sqlite3", "multiprocessing",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="MagicKnightBot",
    debug=False,
    strip=False,
    upx=False,
    icon="game_data/icon.ico",
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
