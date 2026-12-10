"""Backups: making one while the app runs, restoring it, rotation, the daily schedule, the copy folder,
and refusing files that are not genuine backups."""
from __future__ import annotations

import io
import shutil
import sqlite3
import zipfile
from datetime import datetime, timedelta

import pytest

from app.core.config import get_settings
from app.services import backup as bk

pytestmark = pytest.mark.skipif(not bk.supported(), reason="backups from the app need the SQLite database")


@pytest.fixture()
def clean():
    """Each test starts with no backups, default settings and no recorded results."""
    d = get_settings().data_dir

    def wipe():
        shutil.rmtree(d / "backups", ignore_errors=True)
        for f in ("backup-settings.json", "backup-state.json"):
            (d / f).unlink(missing_ok=True)

    wipe()
    yield d
    wipe()


def _students(client, admin) -> set[str]:
    r = client.get("/api/v1/students?page_size=500", headers=admin)
    return {s["first_name"] for s in r.json()["items"]}


def test_backup_now_and_restore_round_trip(client, admin, make, clean):
    upload = get_settings().upload_dir / "backup-probe.txt"
    upload.write_text("before", encoding="utf-8")

    r = client.post("/api/v1/backups", headers=admin)
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["kind"] == "manual" and first["size"] > 0
    with zipfile.ZipFile(clean / "backups" / first["name"]) as z:
        names = set(z.namelist())
        assert {"sms.db", "backup.json", "uploads/backup-probe.txt"} <= names

    later = make.student(make.section()["id"], first_name="AfterBackup")
    upload.write_text("after", encoding="utf-8")
    assert "AfterBackup" in _students(client, admin)

    r = client.post(f"/api/v1/backups/{first['name']}/restore", headers=admin)
    assert r.status_code == 200, r.text
    safety = r.json()["safety_backup"]
    assert safety.startswith("sms-before-restore-")
    assert "AfterBackup" not in _students(client, admin)
    assert upload.read_text(encoding="utf-8") == "before"

    # the automatic safety copy undoes the restore exactly
    r = client.post(f"/api/v1/backups/{safety}/restore", headers=admin)
    assert r.status_code == 200, r.text
    assert "AfterBackup" in _students(client, admin)
    assert upload.read_text(encoding="utf-8") == "after"
    assert client.get(f"/api/v1/students/{later['id']}", headers=admin).status_code == 200

    listing = client.get("/api/v1/backups", headers=admin).json()
    assert {b["kind"] for b in listing["items"]} == {"manual", "before-restore"}
    assert listing["warnings"] == []
    upload.unlink()


def test_download_upload_and_delete(client, admin, clean):
    name = client.post("/api/v1/backups", headers=admin).json()["name"]
    r = client.get(f"/api/v1/backups/{name}/download", headers=admin)
    assert r.status_code == 200 and r.content[:2] == b"PK"

    r = client.post("/api/v1/backups/upload", headers=admin,
                    files={"file": ("from-usb.zip", r.content, "application/zip")})
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "imported"

    assert client.delete(f"/api/v1/backups/{name}", headers=admin).status_code == 204
    assert client.get(f"/api/v1/backups/{name}/download", headers=admin).status_code == 404
    # names are checked, so no other file can be fetched or deleted through these routes
    assert client.get("/api/v1/backups/..%5Csms.db/download", headers=admin).status_code == 404
    assert client.delete("/api/v1/backups/backup-settings.json", headers=admin).status_code == 404


def test_only_permitted_users_download_or_restore(client, admin, make, clean):
    name = client.post("/api/v1/backups", headers=admin).json()["name"]
    _, principal = make.user("principal")  # may back up, may not take the data away or overwrite it
    assert client.post("/api/v1/backups", headers=principal).status_code == 201
    assert client.get(f"/api/v1/backups/{name}/download", headers=principal).status_code == 403
    assert client.post(f"/api/v1/backups/{name}/restore", headers=principal).status_code == 403
    listing = client.get("/api/v1/backups", headers=principal).json()
    assert listing["folder"] is None and "copy_to" not in listing["settings"]
    _, teacher = make.user("class_teacher")
    assert client.get("/api/v1/backups", headers=teacher).status_code == 403
    # restoring onto a fresh install is closed once the school is set up
    r = client.post("/api/v1/system/restore", files={"file": ("b.zip", b"PK", "application/zip")})
    assert r.status_code == 409


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, data in entries.items():
            z.writestr(n, data)
    return buf.getvalue()


def test_foreign_or_unsafe_files_are_refused(client, admin, clean, tmp_path):
    def up(data: bytes):
        return client.post("/api/v1/backups/upload", headers=admin, files={"file": ("x.zip", data, "application/zip")})

    assert "not a zip" in up(b"hello").json()["detail"]
    assert "sms.db is missing" in up(_zip({"other.txt": b"x"})).json()["detail"]
    assert "unexpected entries" in up(_zip({"sms.db": b"x", "../evil.txt": b"x"})).json()["detail"]
    assert "unexpected entries" in up(_zip({"sms.db": b"x", "uploads/../../evil": b"x"})).json()["detail"]

    # a database from a newer program version (unknown migration) is not restored
    db = tmp_path / "sms.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE alembic_version (version_num VARCHAR(32))")
    c.execute("INSERT INTO alembic_version VALUES ('ffffffffffff')")
    c.commit()
    c.close()
    name = up(_zip({"sms.db": db.read_bytes()})).json()["name"]
    r = client.post(f"/api/v1/backups/{name}/restore", headers=admin)
    assert r.status_code == 400 and "newer version" in r.json()["detail"]
    assert client.get("/api/v1/students", headers=admin).status_code == 200  # data untouched


def test_rotation_keeps_newest_daily_and_all_manual(clean):
    bk.save_settings(True, "13:00", 3, "")
    folder = clean / "backups"
    folder.mkdir(parents=True)
    start = datetime(2026, 1, 1, 13, 0)
    for i in range(6):
        (folder / f"sms-daily-{start + timedelta(days=i):%Y%m%d-%H%M%S}.zip").write_bytes(b"x")
    for i in range(7):
        (folder / f"sms-before-upgrade-{start + timedelta(days=i):%Y%m%d-%H%M%S}.zip").write_bytes(b"x")
    (folder / "sms-manual-20250101-090000.zip").write_bytes(b"x")
    bk.prune()
    left = sorted(f.name for f in folder.iterdir())
    assert [n for n in left if "daily" in n] == ["sms-daily-20260104-130000.zip", "sms-daily-20260105-130000.zip",
                                                 "sms-daily-20260106-130000.zip"]
    assert len([n for n in left if "before-upgrade" in n]) == bk.KEEP_SAFETY
    assert "sms-manual-20250101-090000.zip" in left


def test_daily_schedule(clean):
    bk.save_settings(True, "13:00", 30, "")
    folder = clean / "backups"
    folder.mkdir(parents=True)
    morning = datetime(2026, 3, 2, 9, 0)
    boot = morning - timedelta(hours=1)
    (folder / "sms-daily-20260301-130500.zip").write_bytes(b"x")
    assert not bk.due(morning, boot)                         # before the chosen time
    assert bk.due(datetime(2026, 3, 2, 13, 1), boot)         # after it, none yet today
    (folder / "sms-daily-20260302-130100.zip").write_bytes(b"x")
    assert not bk.due(datetime(2026, 3, 2, 18, 0), boot)     # one a day

    # the computer is never on at 13:00: catch up once the newest backup is over a day old
    for f in folder.iterdir():
        f.unlink()
    (folder / "sms-daily-20260301-110000.zip").write_bytes(b"x")
    early = datetime(2026, 3, 2, 11, 30)
    assert not bk.due(early, early - timedelta(minutes=5))   # just started
    assert bk.due(early, early - timedelta(minutes=45))

    bk.save_settings(False, "13:00", 30, "")
    assert not bk.due(datetime(2026, 3, 9, 14, 0), boot)


def test_scheduler_makes_a_daily_backup_and_copies_it(client, clean, tmp_path):
    usb = tmp_path / "usb"
    usb.mkdir()
    bk.save_settings(True, "00:00", 30, str(usb))
    s = bk.Scheduler()
    assert s.tick()
    assert not s.tick()  # already done today
    made = [b for b in bk.list_backups() if b["kind"] == "daily"]
    assert len(made) == 1 and made[0]["copied"]
    assert (usb / made[0]["name"]).is_file()

    # the drive is unplugged: the backup is still made, the failure is shown, and it catches up later
    shutil.rmtree(usb)
    second = bk.create("manual")
    assert not bk.load_state()["last_copy"]["ok"]
    usb.mkdir()
    bk.sync_copies()
    assert (usb / second["name"]).is_file() and bk.load_state()["last_copy"]["ok"]


def test_copy_folder_is_checked(clean, tmp_path):
    with pytest.raises(bk.BackupError, match="full path"):
        bk.save_settings(True, "13:00", 30, "backups")
    with pytest.raises(bk.BackupError, match="not found"):
        bk.save_settings(True, "13:00", 30, str(tmp_path / "missing"))
    with pytest.raises(bk.BackupError, match="outside the program"):
        bk.save_settings(True, "13:00", 30, str(clean / "uploads"))
    with pytest.raises(bk.BackupError, match="HH:MM"):
        bk.save_settings(True, "25:00", 30, "")
