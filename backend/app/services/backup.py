"""Backups of a school's data (installs that use the built-in SQLite database).

A backup is one zip file in <data>/backups:
  sms.db        a consistent copy of the database (SQLite online backup: safe while people are working)
  uploads/...   photos, logos and attachments
  backup.json   what it is: kind, when, program version, database revision

Kinds (part of the file name, sms-<kind>-<YYYYmmdd-HHMMSS>.zip):
  daily           made automatically once a day; the newest `keep` are kept
  manual          "Back up now"; kept until someone deletes it
  imported        a backup file uploaded from another computer or a USB stick; kept until deleted
  before-upgrade  made by the launcher before a new version changes the database; newest 5 kept
  before-restore  the data as it was just before a restore, so a restore can be undone; newest 5 kept

Settings live in <data>/backup-settings.json and the last results in <data>/backup-state.json, outside
the database, so they survive a restore. When a "copy to" folder is set (a USB drive, a second disk or a
network share) every backup is copied there as well; a folder that is not reachable (USB unplugged) is
caught up the next time it is.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import zipfile
from datetime import datetime, timedelta
from datetime import time as dtime
from pathlib import Path

from app.core.config import BACKEND_DIR, get_settings

log = logging.getLogger("sms.backup")

KINDS = ("daily", "manual", "imported", "before-upgrade", "before-restore")
NAME_RE = re.compile(r"^sms-(daily|manual|imported|before-upgrade|before-restore)-(\d{8}-\d{6})\.zip$")
KEEP_SAFETY = 5  # before-upgrade / before-restore copies kept
DEFAULTS = {"enabled": True, "time": "13:00", "keep": 30, "copy_to": ""}
MAX_IMPORT_BYTES = 4 * 1024**3

_lock = threading.RLock()  # one backup / restore / prune at a time


class BackupError(Exception):
    pass


# ---------------------------------------------------------------- places
def supported() -> bool:
    return get_settings().resolved_database_url.startswith("sqlite:///")


def db_file() -> Path:
    return Path(get_settings().resolved_database_url.removeprefix("sqlite:///"))


def backup_dir() -> Path:
    return get_settings().data_dir / "backups"


def _json_file(name: str) -> Path:
    return get_settings().data_dir / name


def _read_json(name: str) -> dict:
    try:
        return json.loads(_json_file(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_json(name: str, data: dict) -> None:
    f = _json_file(name)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, f)


# ---------------------------------------------------------------- settings & state
def load_settings() -> dict:
    saved = _read_json("backup-settings.json")
    return {k: saved.get(k, v) for k, v in DEFAULTS.items()}


def check_copy_folder(path: str) -> Path:
    """The folder backups are also copied to. It must exist now and be writable."""
    p = Path(path)
    if not p.is_absolute():
        raise BackupError("Enter the full path of the folder, for example E:\\School backups")
    data = get_settings().data_dir.resolve()
    try:
        rp = p.resolve()
    except OSError as e:
        raise BackupError(f"That folder cannot be reached: {e.strerror or e}") from e
    if rp == data or data in rp.parents:
        raise BackupError("Choose a folder outside the program's own data folder, ideally on another drive")
    windir = Path(os.environ.get("WINDIR", r"C:\Windows")).resolve()
    if rp == windir or windir in rp.parents:
        raise BackupError("Choose a folder outside the Windows folder")
    if not rp.is_dir():
        raise BackupError("That folder was not found. Plug in the drive or create the folder first.")
    try:
        with tempfile.NamedTemporaryFile(dir=rp, prefix=".sms-write-test-"):
            pass
    except OSError as e:
        raise BackupError(f"Backups cannot be written to that folder: {e.strerror or e}") from e
    return rp


def save_settings(enabled: bool, time: str, keep: int, copy_to: str) -> dict:
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time):
        raise BackupError("Time must be HH:MM, for example 13:00")
    if not 3 <= keep <= 365:
        raise BackupError("Keep between 3 and 365 daily backups")
    copy_to = copy_to.strip()
    if copy_to:
        copy_to = str(check_copy_folder(copy_to))
    s = {"enabled": enabled, "time": time, "keep": keep, "copy_to": copy_to}
    _write_json("backup-settings.json", s)
    return s


def load_state() -> dict:
    return _read_json("backup-state.json")


def _record(key: str, ok: bool, error: str | None = None, **extra) -> None:
    st = load_state()
    st[key] = {"at": datetime.now().isoformat(timespec="seconds"), "ok": ok, "error": error, **extra}
    _write_json("backup-state.json", st)


# ---------------------------------------------------------------- listing
def _parse(name: str) -> tuple[str, datetime] | None:
    m = NAME_RE.match(name)
    return (m.group(1), datetime.strptime(m.group(2), "%Y%m%d-%H%M%S")) if m else None


def _files(folder: Path) -> list[tuple[Path, str, datetime]]:
    if not folder.is_dir():
        return []
    out = [(f, *p) for f in folder.iterdir() if f.is_file() and (p := _parse(f.name))]
    return sorted(out, key=lambda x: x[2], reverse=True)


def _meta(f: Path) -> dict:
    try:
        with zipfile.ZipFile(f) as z:
            return json.loads(z.read("backup.json"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return {}


def list_backups() -> list[dict]:
    copy_to = load_settings()["copy_to"]
    copies = {f.name: f.stat().st_size for f, _, _ in _files(Path(copy_to))} if copy_to else {}
    out = []
    for f, kind, at in _files(backup_dir()):
        size = f.stat().st_size
        m = _meta(f)
        out.append({"name": f.name, "kind": kind, "created": at.isoformat(), "size": size,
                    "version": m.get("app_version"), "school": m.get("school"),
                    "copied": copies.get(f.name) == size})
    return out


def latest(kinds: tuple[str, ...] = KINDS) -> datetime | None:
    return next((at for _, k, at in _files(backup_dir()) if k in kinds), None)


# ---------------------------------------------------------------- making a backup
def _snapshot(dest: Path) -> str | None:
    """Consistent copy of the live database into `dest`; returns its migration revision."""
    src = sqlite3.connect(db_file())
    try:
        out = sqlite3.connect(dest)
        try:
            src.backup(out)
            out.execute("PRAGMA journal_mode=DELETE")  # one self-contained file, no -wal beside it
            ok = out.execute("PRAGMA quick_check").fetchone()[0]
            if ok != "ok":
                raise BackupError(f"The database failed its integrity check: {ok}")
            return _revision(out)
        finally:
            out.close()
    finally:
        src.close()


def _revision(conn: sqlite3.Connection) -> str | None:
    try:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def _school(conn_file: Path) -> str | None:
    try:
        c = sqlite3.connect(conn_file)
        try:
            row = c.execute("SELECT school_name FROM school_profiles ORDER BY id LIMIT 1").fetchone()
            return row[0] if row else None
        finally:
            c.close()
    except sqlite3.Error:
        return None


def create(kind: str = "manual") -> dict:
    """Write a new backup zip and return its listing entry. Raises BackupError."""
    if kind not in KINDS or kind == "imported":
        raise ValueError(kind)
    if not supported():
        raise BackupError("Backups from this screen need the built-in database. "
                          "A PostgreSQL server is backed up with pg_dump.")
    if not db_file().exists():
        raise BackupError("There is no database to back up yet")
    s = get_settings()
    with _lock:
        folder = backup_dir()
        folder.mkdir(parents=True, exist_ok=True)
        at = datetime.now().replace(microsecond=0)
        while (folder / f"sms-{kind}-{at:%Y%m%d-%H%M%S}.zip").exists():
            at += timedelta(seconds=1)
        name = f"sms-{kind}-{at:%Y%m%d-%H%M%S}.zip"
        part = folder / f"{name}.part"
        try:
            with tempfile.TemporaryDirectory(dir=folder, prefix=".snap-") as td:
                snap = Path(td) / "sms.db"
                revision = _snapshot(snap)
                meta = {"kind": kind, "created": at.isoformat(), "app_version": s.app_version,
                        "revision": revision, "school": _school(snap)}
                with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
                    z.write(snap, "sms.db")
                    up = s.upload_dir
                    if up.is_dir():
                        for f in sorted(up.rglob("*")):
                            if f.is_file():
                                z.write(f, "uploads/" + f.relative_to(up).as_posix())
                    z.writestr("backup.json", json.dumps(meta, indent=2))
            os.replace(part, folder / name)
        except Exception as e:
            part.unlink(missing_ok=True)
            msg = str(e) if isinstance(e, BackupError) else f"{type(e).__name__}: {e}"
            _record("last_backup", False, msg, kind=kind)
            log.exception("Backup (%s) failed", kind)
            raise BackupError(f"The backup could not be made. {msg}") from e
        size = (folder / name).stat().st_size
        _record("last_backup", True, kind=kind, file=name, size=size)
        log.info("Backup written: %s (%s bytes)", name, size)
        prune()
    sync_copies()
    return next(b for b in list_backups() if b["name"] == name)


def prune() -> None:
    keep = {"daily": int(load_settings()["keep"]), "before-upgrade": KEEP_SAFETY, "before-restore": KEEP_SAFETY}
    copy_to = load_settings()["copy_to"]
    with _lock:
        for folder in (backup_dir(), Path(copy_to) if copy_to else None):
            if folder is None:
                continue
            seen: dict[str, int] = {}
            for f, kind, _ in _files(folder):
                seen[kind] = seen.get(kind, 0) + 1
                if kind in keep and seen[kind] > keep[kind]:
                    try:
                        f.unlink()
                    except OSError:
                        log.warning("Could not delete old backup %s", f)


def delete(name: str) -> None:
    f = _local(name)
    with _lock:
        f.unlink()


def _local(name: str) -> Path:
    if not _parse(name):
        raise BackupError("Unknown backup")
    f = backup_dir() / name
    if not f.is_file():
        raise BackupError("That backup no longer exists")
    return f


def path_of(name: str) -> Path:
    return _local(name)


def sync_copies() -> None:
    """Copy local backups missing from the "copy to" folder (USB drive, share)."""
    copy_to = load_settings()["copy_to"]
    if not copy_to:
        return
    target = Path(copy_to)
    with _lock:
        try:
            if not target.is_dir():
                raise BackupError(f"The folder {copy_to} cannot be reached. Is the drive plugged in?")
            have = {f.name: f.stat().st_size for f, _, _ in _files(target)}
            keep_daily = int(load_settings()["keep"])
            copied = 0
            daily_seen = 0
            for f, kind, _ in _files(backup_dir()):
                if kind == "daily":
                    daily_seen += 1
                    if daily_seen > keep_daily:
                        continue
                if have.get(f.name) == f.stat().st_size:
                    continue
                part = target / f"{f.name}.part"
                shutil.copyfile(f, part)
                os.replace(part, target / f.name)
                copied += 1
            prev = load_state().get("last_copy") or {}
            if copied or not prev.get("ok", False):
                _record("last_copy", True, folder=copy_to, copied=copied)
            if copied:
                prune()
        except (OSError, BackupError) as e:
            msg = str(e) if isinstance(e, BackupError) else (e.strerror or str(e))
            prev = load_state().get("last_copy") or {}
            if prev.get("ok", True) or prev.get("error") != msg:
                log.warning("Copying backups to %s failed: %s", copy_to, msg)
            _record("last_copy", False, msg, folder=copy_to)


# ---------------------------------------------------------------- import & restore
def _check_zip(f: Path) -> dict:
    try:
        with zipfile.ZipFile(f) as z:
            names = z.namelist()
            if "sms.db" not in names:
                raise BackupError("This file is not a school backup (sms.db is missing)")
            for n in names:
                if n in ("sms.db", "backup.json") or n.endswith("/"):
                    continue
                parts = n.split("/")
                if parts[0] != "uploads" or ".." in parts or n.startswith("/") or ":" in n or "\\" in n:
                    raise BackupError("This backup file contains unexpected entries and was not used")
            try:
                return json.loads(z.read("backup.json"))
            except (KeyError, ValueError):
                return {}
    except zipfile.BadZipFile as e:
        raise BackupError("This file is not a school backup (not a zip file), or it is damaged") from e


def import_file(src) -> dict:
    """Store an uploaded backup zip (a file object) next to the others, after checking it."""
    with _lock:
        folder = backup_dir()
        folder.mkdir(parents=True, exist_ok=True)
        at = datetime.now().replace(microsecond=0)
        while (folder / f"sms-imported-{at:%Y%m%d-%H%M%S}.zip").exists():
            at += timedelta(seconds=1)
        name = f"sms-imported-{at:%Y%m%d-%H%M%S}.zip"
        part = folder / f"{name}.part"
        try:
            size = 0
            with open(part, "wb") as out:
                while chunk := src.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_IMPORT_BYTES:
                        raise BackupError("The file is too large to be a school backup")
                    out.write(chunk)
            _check_zip(part)
            os.replace(part, folder / name)
        finally:
            part.unlink(missing_ok=True)
    return next(b for b in list_backups() if b["name"] == name)


def alembic_dir() -> Path:
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) / "alembic" if bundle else BACKEND_DIR / "alembic"


def alembic_config():
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(alembic_dir()))
    return cfg


def _known_revision(rev: str | None) -> bool:
    from alembic.script import ScriptDirectory

    if rev is None:
        return False
    try:
        return ScriptDirectory.from_config(alembic_config()).get_revision(rev) is not None
    except Exception:
        return False


def restore(name: str) -> dict:
    """Replace the school's data with a backup. A before-restore backup is made first.

    The caller must drop pooled database connections afterwards (engine.dispose()).
    """
    if not supported():
        raise BackupError("Restoring needs the built-in database")
    f = _local(name)
    meta = _check_zip(f)
    s = get_settings()
    with _lock:
        with tempfile.TemporaryDirectory(dir=backup_dir(), prefix=".restore-") as td:
            tmp_db = Path(td) / "sms.db"
            with zipfile.ZipFile(f) as z, z.open("sms.db") as src, open(tmp_db, "wb") as out:
                shutil.copyfileobj(src, out)
            conn = sqlite3.connect(tmp_db)
            try:
                if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise BackupError("The database inside this backup is damaged")
                rev = _revision(conn)
            finally:
                conn.close()
            if not _known_revision(rev):
                raise BackupError("This backup was made by a newer version of the program, or is not a "
                                  "backup of this program. Install the newest version first.")

            safety = create("before-restore") if db_file().exists() else None

            src = sqlite3.connect(tmp_db)
            try:
                dst = sqlite3.connect(db_file(), timeout=30)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()

            from alembic import command

            command.upgrade(alembic_config(), "head")  # a backup from an older version

            up = s.upload_dir
            with zipfile.ZipFile(f) as z:
                old = up.with_name(f"uploads-replaced-{datetime.now():%Y%m%d%H%M%S}")
                try:
                    if up.exists():
                        up.rename(old)
                except OSError:  # a file is open: overwrite in place instead
                    old = None
                up.mkdir(parents=True, exist_ok=True)
                root = up.resolve()
                for n in z.namelist():
                    if not n.startswith("uploads/") or n.endswith("/"):
                        continue
                    dest = (up / n[len("uploads/"):]).resolve()
                    if root not in dest.parents:
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(n) as src_f, open(dest, "wb") as out_f:
                        shutil.copyfileobj(src_f, out_f)
                if old is not None:
                    shutil.rmtree(old, ignore_errors=True)
        _record("last_restore", True, file=name, safety=safety["name"] if safety else None)
        log.info("Restored backup %s (safety copy %s)", name, safety and safety["name"])
    return {"restored": name, "created": meta.get("created"), "safety_backup": safety["name"] if safety else None}


# ---------------------------------------------------------------- daily schedule
def due(now: datetime, started: datetime) -> bool:
    cfg = load_settings()
    if not cfg["enabled"]:
        return False
    last_daily = latest(("daily",))
    if last_daily and last_daily.date() == now.date():
        return False
    h, m = (int(x) for x in cfg["time"].split(":"))
    if now.time() >= dtime(h, m):
        return True
    # The computer is never on at the chosen time: still back up when the newest backup of any kind is
    # more than a day old, once the server has been running for half an hour.
    newest = latest()
    return (newest is None or now - newest > timedelta(hours=24)) and now - started >= timedelta(minutes=30)


class Scheduler:
    """Background thread: the daily backup, and catching up copies to the "copy to" folder."""

    def __init__(self, interval: int = 60):
        self.interval = interval
        self.started = datetime.now()
        self._retry_after: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="backup-scheduler", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def tick(self, now: datetime | None = None) -> bool:
        now = now or datetime.now()
        if self._retry_after and now < self._retry_after:
            return False
        if not due(now, self.started):
            return False
        try:
            create("daily")
            self._retry_after = None
            return True
        except BackupError:
            self._retry_after = now + timedelta(minutes=30)
            return False

    def _run(self) -> None:
        n = 0
        while not self._stop.wait(self.interval):
            try:
                if not self.tick():
                    n += 1
                    if n % 10 == 0:  # every ~10 minutes: a USB drive may have been plugged back in
                        sync_copies()
            except Exception:
                log.exception("Backup scheduler tick failed")
