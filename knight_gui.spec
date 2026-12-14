# -*- mode: python ; coding: utf-8 -*-
"""魔法骑士挂机助手 · PyInstaller 打包配置（精简版单文件 exe，LZMA 内嵌 Playwright driver）"""
import io
import lzma
import os
import tarfile
from PyInstaller.utils.hooks import collect_submodules
import playwright

PW_DIR = os.path.dirname(playwright.__file__)
DRIVER = os.path.join(PW_DIR, "driver")

# 剔除开发/调试静态资源并用 LZMA 极限压缩 Playwright driver（减重约 15MB+）
os.makedirs("_build_tmp", exist_ok=True)
DRIVER_XZ = os.path.abspath(os.path.join("_build_tmp", "driver.tar.xz"))
_tar_buf = io.BytesIO()
with tarfile.open(fileobj=_tar_buf, mode="w") as tf:
    for root, _, files in os.walk(DRIVER):
        for fn in files:
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, DRIVER).replace("\\", "/")
            if (rel.startswith("package/lib/vite/")
                    or rel.startswith("package/types/")
                    or rel == "package/lib/webp_codec.wasm"
                    or rel.endswith(".sh")
                    or rel.endswith(".ps1")
                    or "LICENSE" in rel):
                continue
            tf.add(p, arcname=rel)
with open(DRIVER_XZ, "wb") as f:
    f.write(lzma.compress(_tar_buf.getvalue(), preset=9 | lzma.PRESET_EXTREME))

datas = [(DRIVER_XZ, "."), ("icon.ico", "."), ("logo.png", ".")]
hiddenimports = ["playwright", "playwright.sync_api", "greenlet", "PIL", "PIL.Image", "PIL.ImageDraw", "PIL.ImageTk", "PIL.ImageFont"]
hiddenimports += [m for m in collect_submodules("playwright") if "async_api" not in m]

a = Analysis(
    ["knight_gui.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib", "numpy", "pandas", "scipy", "pytest",
        "IPython", "notebook", "tkinter.test", "unittest", "pydoc", "doctest",
        "difflib", "ftplib", "imaplib", "poplib", "smtplib", "telnetlib",
        "xmlrpc", "lib2to3", "ensurepip", "venv", "pip", "setuptools",
        "pkg_resources", "sqlite3", "multiprocessing", "playwright.async_api",
    ],
    noarchive=False,
)
a.datas = [d for d in a.datas if not d[0].replace("\\", "/").startswith("playwright/driver/")]
a.binaries = [b for b in a.binaries if not b[0].replace("\\", "/").startswith("playwright/driver/")]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="魔法骑士挂机助手",
    debug=False,
    strip=False,
    upx=False,
    icon="icon.ico",
    console=False,                 # 纯 GUI，不弹黑色控制台
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
