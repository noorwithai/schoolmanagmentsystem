"""Authentication: login, refresh-token rotation, logout, profile, password change."""
from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import Ctx, get_ctx, get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import login_limiter
from app.core.security import (
    create_access_token,
    hash_password,
    hash_token,
    needs_rehash,
    new_refresh_token,
    validate_password_strength,
    verify_password,
)
from app.models import Campus, LoginActivity, RefreshToken, SchoolProfile, User
from app.services.common import audit

router = APIRouter(prefix="/auth", tags=["auth"])
REFRESH_COOKIE = "sms_refresh"


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    must_change_password: bool = False


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _issue_tokens(db: Session, user: User, response: Response, request: Request,
                  family_id: str | None = None) -> tuple[TokenOut, RefreshToken]:
    s = get_settings()
    raw, digest = new_refresh_token()
    rt = RefreshToken(
        user_id=user.id,
        token_hash=digest,
        family_id=family_id or secrets.token_hex(16),
        expires_at=datetime.now(UTC) + timedelta(days=s.refresh_token_days),
        ip_address=request.client.host if request.client else None,
        user_agent=(request.headers.get("user-agent") or "")[:300],
    )
    db.add(rt)
    db.flush()
    response.set_cookie(
        REFRESH_COOKIE,
        raw,
        max_age=s.refresh_token_days * 86400,
        httponly=True,
        secure=s.environment == "production",
        samesite="strict",
        path="/api/v1/auth",
    )
    return TokenOut(
        access_token=create_access_token(user.id, user.token_version, user.campus_id),
        expires_in=s.access_token_minutes * 60,
        must_change_password=user.must_change_password,
    ), rt


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    ip = request.client.host if request.client else "unknown"
    username = body.username.strip().lower()
    ua = (request.headers.get("user-agent") or "")[:300]

    def record(success: bool, reason: str | None, user: User | None = None) -> None:
        db.add(LoginActivity(user_id=user.id if user else None, username=username,
                             success=success, reason=reason, ip_address=ip, user_agent=ua))
        db.commit()

    if not login_limiter.hit(f"{ip}:{username}", s.login_rate_limit, s.login_rate_window_seconds):
        record(False, "rate_limited")
        raise HTTPException(429, "Too many login attempts. Please wait a few minutes.")

    user = db.scalar(select(User).where(User.username == username))
    now = datetime.now(UTC)
    if user and user.locked_until and _as_aware(user.locked_until) > now:
        record(False, "locked", user)
        raise HTTPException(423, "Account temporarily locked after repeated failed logins.")
    if user is None or not verify_password(body.password, user.password_hash):
        if user:
            user.failed_login_count += 1
            if user.failed_login_count >= s.max_failed_logins:
                user.locked_until = now + timedelta(minutes=s.lockout_minutes)
                user.failed_login_count = 0
        record(False, "bad_credentials", user)
        raise HTTPException(401, "Invalid username or password")
    if not user.is_active:
        record(False, "inactive", user)
        raise HTTPException(403, "This account is disabled")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    out, _ = _issue_tokens(db, user, response, request)
    record(True, None, user)
    return out


@router.post("/refresh", response_model=TokenOut)
def refresh(request: Request, response: Response, db: Session = Depends(get_db),
            sms_refresh: str | None = Cookie(default=None)):
    if not sms_refresh:
        raise HTTPException(401, "No refresh token")
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(sms_refresh)))
    if token is None:
        raise HTTPException(401, "Invalid refresh token")
    now = datetime.now(UTC)
    if token.revoked_at is not None:
        # Reuse of a rotated token: assume theft, revoke the whole family.
        db.execute(update(RefreshToken)
                   .where(RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None))
                   .values(revoked_at=now))
        db.commit()
        response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")
        raise HTTPException(401, "Refresh token reuse detected; please sign in again")
    if _as_aware(token.expires_at) <= now:
        raise HTTPException(401, "Session expired; please sign in again")
    user = db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, "Account unavailable")
    token.revoked_at = now
    out, new = _issue_tokens(db, user, response, request, family_id=token.family_id)
    token.replaced_by_id = new.id
    db.commit()
    return out


@router.post("/logout", status_code=204)
def logout(response: Response, db: Session = Depends(get_db),
           sms_refresh: str | None = Cookie(default=None)):
    if sms_refresh:
        token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(sms_refresh)))
        if token:
            db.execute(update(RefreshToken)
                       .where(RefreshToken.family_id == token.family_id,
                              RefreshToken.revoked_at.is_(None))
                       .values(revoked_at=datetime.now(UTC)))
            db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")


@router.get("/me")
def me(ctx: Ctx = Depends(get_ctx)):
    u = ctx.user
    profile = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    campus = ctx.db.get(Campus, ctx.campus_id)
    campuses = (
        ctx.db.scalars(select(Campus).where(Campus.is_active.is_(True)).order_by(Campus.id)).all()
        if u.campus_id is None else [campus]
    )
    return {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "email": u.email,
        "preferred_language": u.preferred_language,
        "must_change_password": u.must_change_password,
        "roles": sorted(ctx.roles),
        "permissions": sorted(ctx.permissions),
        "campus": {"id": campus.id, "name": campus.name, "code": campus.code},
        "campuses": [{"id": c.id, "name": c.name, "code": c.code} for c in campuses],
        "school": {
            "name": profile.school_name if profile else "Sunlight Model School",
            "name_ur": profile.school_name_ur if profile else None,
            "logo_url": f"/api/v1/settings/files/logo?campus_id={ctx.campus_id}"
            if profile and profile.logo_path else None,
            "currency": profile.currency if profile else "PKR",
            "theme_color": profile.theme_color if profile else "teal",
            "date_format": profile.date_format if profile else "DD-MM-YYYY",
        },
    }


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordIn, request: Request, response: Response,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    err = validate_password_strength(body.new_password)
    if err:
        raise HTTPException(422, err)
    if verify_password(body.new_password, user.password_hash):
        raise HTTPException(422, "New password must be different from the current one")
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    user.token_version += 1  # invalidates outstanding access tokens
    db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id,
                                          RefreshToken.revoked_at.is_(None))
               .values(revoked_at=datetime.now(UTC)))
    audit(db, user_id=user.id, campus_id=user.campus_id, action="change_password",
          entity_type="user", entity_id=user.id, ip=request.client.host if request.client else None)
    db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")
