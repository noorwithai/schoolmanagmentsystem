"""Health, version and the first-time setup wizard (only usable before any user exists)."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import validate_password_strength
from app.services.bootstrap import initialize_school, is_initialized
from app.services.common import audit

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    s = get_settings()
    return {"status": "ok", "version": s.app_version,
            "database": "postgresql" if s.resolved_database_url.startswith("postgresql") else "sqlite"}


@router.get("/setup-status")
def setup_status(db: Session = Depends(get_db)):
    return {"initialized": is_initialized(db), "version": get_settings().app_version}


class SetupIn(BaseModel):
    school_name: str = Field(default="Sunlight Model School", min_length=2, max_length=200)
    campus_name: str = Field(default="Main Campus", min_length=2, max_length=150)
    campus_code: str = Field(default="MAIN", min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    address: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=50)
    admin_full_name: str = Field(min_length=2, max_length=150)
    admin_username: str = Field(min_length=3, max_length=60, pattern=r"^[a-zA-Z0-9_.-]+$")
    admin_password: str = Field(min_length=8, max_length=200)
    session_name: str = Field(min_length=4, max_length=30)
    session_start: date
    session_end: date
    create_default_classes: bool = True

    @model_validator(mode="after")
    def _check(self):
        if self.session_end <= self.session_start:
            raise ValueError("Session end must be after its start")
        err = validate_password_strength(self.admin_password)
        if err:
            raise ValueError(err)
        return self


@router.post("/setup", status_code=201)
def first_time_setup(body: SetupIn, db: Session = Depends(get_db)):
    if is_initialized(db):
        raise HTTPException(409, "The system is already set up")
    admin = initialize_school(db, **body.model_dump())
    audit(db, user_id=admin.id, campus_id=None, action="setup", entity_type="system",
          summary=f"Initial setup for {body.school_name}")
    db.commit()
    return {"ok": True, "admin_username": admin.username}
