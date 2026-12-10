"""Request dependencies: authentication, campus isolation, permissions, data scope."""
from __future__ import annotations

from dataclasses import dataclass, field

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import ALL_CAMPUS_ROLES, PORTAL_ROLES, TEACHER_ROLES
from app.core.security import decode_access_token
from app.models import (
    AcademicSession,
    Campus,
    Employee,
    Guardian,
    Section,
    Student,
    StudentGuardian,
    TeacherAssignment,
    User,
)

bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise _unauthorized()
    try:
        payload = decode_access_token(creds.credentials)
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Session expired") from None
    except jwt.InvalidTokenError:
        raise _unauthorized("Invalid token") from None
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active or user.token_version != payload.get("tv"):
        raise _unauthorized("Session no longer valid")
    return user


@dataclass
class Ctx:
    """Everything a request handler needs about who is asking and where."""

    user: User
    db: Session
    campus_id: int
    ip: str | None
    permissions: set[str] = field(default_factory=set)
    roles: set[str] = field(default_factory=set)

    def has(self, perm: str) -> bool:
        return perm in self.permissions

    @property
    def is_teacher_only(self) -> bool:
        """Teachers without any broader academic role are limited to their sections."""
        return bool(self.roles & TEACHER_ROLES) and not (self.roles - TEACHER_ROLES - PORTAL_ROLES)

    @property
    def is_portal_only(self) -> bool:
        return bool(self.roles) and self.roles <= PORTAL_ROLES

    def current_session(self) -> AcademicSession:
        sess = self.db.scalar(
            select(AcademicSession).where(
                AcademicSession.campus_id == self.campus_id, AcademicSession.is_current.is_(True)
            )
        )
        if sess is None:
            raise HTTPException(400, "No current academic session is configured for this campus.")
        return sess

    def allowed_section_ids(self) -> set[int] | None:
        """None = unrestricted; otherwise the set of sections this user may access."""
        if not self.is_teacher_only:
            return None
        emp = self.db.scalar(select(Employee).where(Employee.user_id == self.user.id))
        if emp is None:
            return set()
        ids = set(
            self.db.scalars(
                select(TeacherAssignment.section_id).where(TeacherAssignment.employee_id == emp.id)
            )
        )
        ids |= set(self.db.scalars(select(Section.id).where(Section.class_teacher_id == emp.id)))
        return ids

    def ensure_section_access(self, section_id: int) -> Section:
        section = self.db.get(Section, section_id)
        if section is None or section.campus_id != self.campus_id:
            raise HTTPException(404, "Section not found")
        allowed = self.allowed_section_ids()
        if allowed is not None and section_id not in allowed:
            raise HTTPException(403, "You are not assigned to this class/section")
        return section

    def portal_student_ids(self) -> set[int]:
        """Students a parent/student portal user may see."""
        ids: set[int] = set()
        guardian = self.db.scalar(select(Guardian).where(Guardian.user_id == self.user.id))
        if guardian:
            ids |= set(
                self.db.scalars(
                    select(StudentGuardian.student_id).where(StudentGuardian.guardian_id == guardian.id)
                )
            )
        return ids

    def get_student(self, student_id: int, *, include_deleted: bool = False) -> Student:
        st = self.db.get(Student, student_id)
        if st is None or st.campus_id != self.campus_id or (st.deleted_at and not include_deleted):
            raise HTTPException(404, "Student not found")
        allowed = self.allowed_section_ids()
        if allowed is not None:
            active = [e.section_id for e in st.enrollments if e.status == "active"]
            if not set(active) & allowed:
                raise HTTPException(403, "You are not assigned to this student's class")
        return st


def get_ctx(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    x_campus_id: int | None = Header(default=None),
) -> Ctx:
    roles = user.role_codes
    if user.campus_id is not None:
        campus_id = user.campus_id
        if x_campus_id is not None and x_campus_id != campus_id:
            raise HTTPException(403, "You do not have access to that campus")
    else:
        if not roles & ALL_CAMPUS_ROLES:
            raise HTTPException(403, "User is not assigned to a campus")
        if x_campus_id is not None:
            campus_id = x_campus_id
        else:
            first = db.scalar(select(Campus.id).where(Campus.is_active.is_(True)).order_by(Campus.id))
            if first is None:
                raise HTTPException(400, "No campus configured")
            campus_id = first
    campus = db.get(Campus, campus_id)
    if campus is None or not campus.is_active:
        raise HTTPException(404, "Campus not found or inactive")
    ip = request.client.host if request.client else None
    return Ctx(user=user, db=db, campus_id=campus_id, ip=ip,
               permissions=user.permission_codes, roles=roles)


def require(*perms: str):
    """Dependency factory: the user must hold ALL listed permissions."""

    def checker(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        missing = [p for p in perms if not ctx.has(p)]
        if missing:
            raise HTTPException(403, f"Permission denied: {', '.join(missing)}")
        return ctx

    return checker


def require_any(*perms: str):
    """Dependency factory: the user must hold AT LEAST ONE of the listed permissions."""

    def checker(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        if not any(ctx.has(p) for p in perms):
            raise HTTPException(403, f"Permission denied: one of {', '.join(perms)}")
        return ctx

    return checker
