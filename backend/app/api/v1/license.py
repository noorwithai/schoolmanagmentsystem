"""License status and activation.

These two routes stay open when there is no usable license: they are how a new install, or one whose
license has run out, gets going again. Replacing a key that still works needs settings.edit, so
nobody walks up to a running school PC and swaps its license.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import bearer, get_ctx, get_current_user
from app.core import license as lic
from app.core.config import get_settings
from app.core.database import get_db

router = APIRouter(prefix="/license", tags=["license"])


@router.get("")
def license_status():
    s = get_settings()
    return {"required": s.license_required, **lic.current()}


class KeyIn(BaseModel):
    key: str = Field(min_length=20, max_length=4000)


@router.post("")
def activate(
    body: KeyIn,
    request: Request,
    db: Session = Depends(get_db),
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    x_campus_id: int | None = Header(default=None),
):
    if lic.current()["state"] in lic.USABLE:
        # A working license is only replaced by someone allowed to change settings.
        try:
            ctx = get_ctx(request=request, user=get_current_user(creds=creds, db=db), db=db, x_campus_id=x_campus_id)
        except HTTPException:
            raise HTTPException(401, "Sign in as an administrator to replace the license") from None
        if not ctx.has("settings.edit"):
            raise HTTPException(403, "Only an administrator can replace the license")
    try:
        lic.install(body.key)
    except lic.LicenseError as e:
        raise HTTPException(400, str(e)) from None
    return {"required": get_settings().license_required, **lic.current()}
