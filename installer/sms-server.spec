# PyInstaller recipe for sms-server.exe (run by scripts/build-installer.ps1).
# One folder, not one file: it starts faster and antivirus programs flag it far less often.
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent  # noqa: F821  (SPECPATH is provided by PyInstaller)
BACKEND = ROOT / "backend"

hidden = (
    collect_submodules("app")          # routers, models and services (alembic's env.py imports them by name)
    + collect_submodules("uvicorn")    # uvicorn picks its loop / protocol / lifespan modules at run time
    + collect_submodules("pg8000")
    + collect_submodules("reportlab")  # barcodes, fonts and renderers are loaded by name at run time
    + ["argon2", "argon2._ffi", "_cffi_backend", "openpyxl", "email_validator", "multipart", "python_multipart"]
)

datas = [
    (str(ROOT / "frontend" / "dist"), "frontend"),
    (str(BACKEND / "alembic"), "alembic"),
] + collect_data_files("reportlab") + collect_data_files("openpyxl")

a = Analysis(
    [str(BACKEND / "launcher.py")],
    pathex=[str(BACKEND)],
    datas=datas,
    hiddenimports=hidden,
    excludes=["pytest", "httpx", "tkinter", "webview.platforms.android", "webview.platforms.cocoa",
              "webview.platforms.gtk", "webview.platforms.qt", "app.seed", "app.copy_sqlite_to_postgres"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="sms-server",
    icon=str(ROOT / "installer" / "sms.ico"),
    console=False,  # runs in the background; output goes to <data>\logs\console.log
    version=str(ROOT / "installer" / "version-info.txt"),
)
# The desktop app: the same program under the name "Sunlight SMS.exe", which opens the system in a
# window of its own (launcher.py checks its own name). Shares the files above, so it adds almost nothing.
desktop = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Sunlight SMS",
    icon=str(ROOT / "installer" / "sms.ico"),
    console=False,
    version=str(ROOT / "installer" / "version-info.txt"),
)
coll = COLLECT(exe, desktop, a.binaries, a.datas, name="sms-server")
