"""Entry point of the installed program (sms-server.exe, built by scripts/build-installer.ps1).

    sms-server.exe            run the school server (Windows starts it at boot as a background task)
    sms-server.exe --open     open the app in the browser, waiting for the server if it is starting

Everything a school owns lives in the data folder, by default C:\\ProgramData\\SunlightSMS:
  sms.db         the database (SQLite)
  license.key    the school's license
  server.json    port and network settings ({"port": 8000, "lan": true})
  uploads\\, logs\\, backups\\
Installing a newer version replaces only the program files. Before the database is upgraded to a
new version it is copied to backups\\ first. The server also backs up every day
(app/services/backup.py).
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

PRODUCT = "Sunlight School Management System"
DEFAULTS = {"port": 8000, "lan": True}


def bundle_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def data_dir() -> Path:
    if os.environ.get("SMS_DATA_DIR"):
        return Path(os.environ["SMS_DATA_DIR"])
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "SunlightSMS"


def server_config(data: Path) -> dict:
    f = data / "server.json"
    cfg = dict(DEFAULTS)
    if f.exists():
        try:
            cfg.update(json.loads(f.read_text(encoding="utf-8")))
        except ValueError:
            pass
    else:
        f.write_text(json.dumps(DEFAULTS, indent=2), encoding="utf-8")
    return cfg


def message_box(text: str, error: bool = False) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, PRODUCT, 0x10 if error else 0x40)
    except Exception:
        print(text)


def open_app() -> int:
    data = data_dir()
    port = server_config(data)["port"] if data.exists() else DEFAULTS["port"]
    url = f"http://localhost:{port}"
    for _ in range(60):  # right after boot the server may still be starting
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/system/health", timeout=2):
                webbrowser.open(url)
                return 0
        except Exception:
            time.sleep(1)
    message_box("The school server is not running.\n\nRestart this computer. If the problem continues, "
                f"send the files in {data / 'logs'} to your supplier.", error=True)
    return 1


def backup_before_upgrade(data: Path, version: str) -> None:
    """A new version is about to change the database: keep a copy of it as it is, in backups."""
    marker = data / "version.txt"
    previous = marker.read_text(encoding="utf-8").strip() if marker.exists() else None
    if (data / "sms.db").exists() and previous != version:
        from app.services import backup

        backup.create("before-upgrade")


def serve() -> int:
    data = data_dir()
    data.mkdir(parents=True, exist_ok=True)
    (data / "logs").mkdir(exist_ok=True)
    if sys.stdout is None or sys.stderr is None:  # windowed build: no console to write to
        log = open(data / "logs" / "console.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    cfg = server_config(data)
    bundle = bundle_dir()

    # Set before the app is imported: settings are read once. Forced, not defaulted, so the license
    # check cannot be switched off from the environment.
    os.environ["SMS_DATA_DIR"] = str(data)
    os.environ["SMS_DATABASE_URL"] = f"sqlite:///{(data / 'sms.db').as_posix()}"
    os.environ["SMS_ENVIRONMENT"] = "production"
    os.environ["SMS_LICENSE_REQUIRED"] = "1"
    os.environ["SMS_FRONTEND_DIR"] = str(bundle / "frontend")

    from app.core.config import get_settings

    version = get_settings().app_version
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} starting {PRODUCT} {version}, data in {data}", flush=True)
    backup_before_upgrade(data, version)

    from app.core import license as lic

    note = lic.adopt_bundled()  # a per-school installer brings the school's key with it
    if note:
        print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {note}", flush=True)

    from alembic import command

    from app.services.backup import alembic_config

    command.upgrade(alembic_config(), "head")
    (data / "version.txt").write_text(version, encoding="utf-8")

    import uvicorn

    from app.main import app

    uvicorn.run(app, host="0.0.0.0" if cfg.get("lan", True) else "127.0.0.1", port=int(cfg["port"]),
                log_level="info", access_log=False)
    return 0


if __name__ == "__main__":
    if "--open" in sys.argv:
        sys.exit(open_app())
    try:
        sys.exit(serve())
    except Exception:
        import traceback

        traceback.print_exc()
        sys.stderr.flush()
        raise
