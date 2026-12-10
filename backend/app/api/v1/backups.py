"""Backups: the list, "Back up now", daily-backup settings, download, upload and restore.

backup.view     see the list and when the last backup was made
backup.create   back up now
backup.approve  change the settings, download, upload, delete and restore (a backup file holds all the
                school's data, password hashes included; only the super administrator has this by default)

Restoring on a fresh install (moving to a new computer) goes through /system/restore instead, which is
open only until the first user exists, like the setup wizard.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Ctx, require
from app.core.database import SessionLocal, engine, get_db
from app.services import backup as bk
from app.services.bootstrap import is_initialized, prepare_all_campuses, sync_permissions
from app.services.common import audit, audit_ctx

router = APIRouter(prefix="/backups", tags=["backups"])
public = APIRouter(prefix="/system", tags=["system"])


def _fail(e: bk.BackupError):
    raise HTTPException(400, str(e)) from e


@router.get("")
def overview(ctx: Ctx = Depends(require("backup.view"))):
    cfg = bk.load_settings()
    items = bk.list_backups() if bk.supported() else []
    newest = bk.latest()
    state = bk.load_state()
    warnings = []
    if not bk.supported():
        warnings.append("This installation uses a PostgreSQL server; back it up with pg_dump.")
    elif not cfg["enabled"]:
        warnings.append("Daily backups are switched off.")
    elif newest is None or datetime.now() - newest > timedelta(days=2):
        warnings.append("No backup has been made in the last two days.")
    copy = state.get("last_copy")
    if cfg["copy_to"] and copy and not copy.get("ok"):
        warnings.append(f"Backups could not be copied to {cfg['copy_to']}: {copy.get('error')}")
    last = state.get("last_backup")
    if last and not last.get("ok"):
        warnings.append(f"The last backup attempt failed: {last.get('error')}")
    show = ctx.has("backup.approve")
    return {
        "supported": bk.supported(),
        "folder": str(bk.backup_dir()) if show else None,
        "settings": cfg if show else {k: cfg[k] for k in ("enabled", "time", "keep")},
        "last_backup": newest.isoformat() if newest else None,
        "last_copy": copy if show else None,
        "warnings": warnings,
        "items": items,
    }


@router.post("", status_code=201)
def back_up_now(ctx: Ctx = Depends(require("backup.create"))):
    try:
        b = bk.create("manual")
    except bk.BackupError as e:
        _fail(e)
    audit_ctx(ctx, "create", "backup", b["name"], f"Backup made ({b['size']:,} bytes)")
    ctx.db.commit()
    return b


class SettingsIn(BaseModel):
    enabled: bool
    time: str = Field(pattern=r"^\d\d:\d\d$")
    keep: int = Field(ge=3, le=365)
    copy_to: str = Field(default="", max_length=400)


@router.put("/settings")
def update_settings(body: SettingsIn, ctx: Ctx = Depends(require("backup.approve"))):
    try:
        cfg = bk.save_settings(body.enabled, body.time, body.keep, body.copy_to)
    except bk.BackupError as e:
        _fail(e)
    audit_ctx(ctx, "update", "backup_settings", None, "Backup settings changed", changes=cfg)
    ctx.db.commit()
    bk.sync_copies()
    return cfg


@router.get("/{name}/download")
def download(name: str, ctx: Ctx = Depends(require("backup.approve"))):
    try:
        f = bk.path_of(name)
    except bk.BackupError as e:
        raise HTTPException(404, str(e)) from e
    audit_ctx(ctx, "export", "backup", name, "Backup downloaded")
    ctx.db.commit()
    return FileResponse(f, media_type="application/zip", filename=name)


@router.delete("/{name}", status_code=204)
def remove(name: str, ctx: Ctx = Depends(require("backup.approve"))):
    try:
        bk.delete(name)
    except bk.BackupError as e:
        raise HTTPException(404, str(e)) from e
    audit_ctx(ctx, "delete", "backup", name, "Backup deleted")
    ctx.db.commit()


@router.post("/upload", status_code=201)
def upload(file: UploadFile = File(...), ctx: Ctx = Depends(require("backup.approve"))):
    try:
        b = bk.import_file(file.file)
    except bk.BackupError as e:
        _fail(e)
    audit_ctx(ctx, "create", "backup", b["name"], f"Backup file uploaded ({file.filename})")
    ctx.db.commit()
    return b


def _after_restore(username: str | None, name: str, ip: str | None) -> None:
    engine.dispose()  # pooled connections still point at the replaced pages
    with SessionLocal() as db:
        sync_permissions(db)
        prepare_all_campuses(db)
        audit(db, user_id=None, campus_id=None, action="restore", entity_type="backup", entity_id=name,
              summary=f"Data restored from {name}" + (f" by {username}" if username else ""), ip=ip)
        db.commit()


@router.post("/{name}/restore")
def restore(name: str, ctx: Ctx = Depends(require("backup.approve"))):
    username, ip = ctx.user.username, ctx.ip
    ctx.db.rollback()
    ctx.db.close()  # nothing of this request may hold the database while it is replaced
    try:
        r = bk.restore(name)
    except bk.BackupError as e:
        _fail(e)
    _after_restore(username, name, ip)
    return r


@public.post("/restore")
def restore_on_new_install(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Moving to a new computer: restore a backup instead of running the setup wizard."""
    if is_initialized(db):
        raise HTTPException(409, "This system is already set up. Restore from the Backups page instead.")
    db.close()
    try:
        b = bk.import_file(file.file)
        r = bk.restore(b["name"])
    except bk.BackupError as e:
        _fail(e)
    _after_restore(None, b["name"], None)
    return r
