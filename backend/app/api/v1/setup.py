"""School setup: profile/settings, campuses, sessions, classes, sections, subjects."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.api.deps import Ctx, get_ctx, require
from app.core.config import get_settings
from app.models import (
    AcademicSession,
    Campus,
    ClassSubject,
    Employee,
    Enrollment,
    FeeCategory,
    SchoolClass,
    SchoolProfile,
    Section,
    Subject,
)
from app.services.common import apply_changes, audit_ctx
from app.services.files import save_upload

router = APIRouter(tags=["setup"])


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- school profile
class ProfileIn(BaseModel):
    school_name: str = Field(min_length=2, max_length=200)
    school_name_ur: str | None = Field(default=None, max_length=200)
    tagline: str | None = Field(default=None, max_length=200)
    principal_name: str | None = Field(default=None, max_length=150)
    address: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=120)
    website: str | None = Field(default=None, max_length=150)
    currency: str = Field(default="PKR", max_length=10)
    date_format: str = Field(default="DD-MM-YYYY", pattern=r"^(DD-MM-YYYY|DD/MM/YYYY|YYYY-MM-DD|MM/DD/YYYY)$")
    school_start_time: str = Field(default="08:00", pattern=r"^\d{2}:\d{2}$")
    school_end_time: str = Field(default="13:30", pattern=r"^\d{2}:\d{2}$")
    financial_year_start_month: int = Field(default=7, ge=1, le=12)
    default_language: str = Field(default="en", pattern=r"^(en|ur)$")
    theme_color: str = Field(default="teal", max_length=20)
    late_fee_per_day: int = Field(default=0, ge=0, le=10000)
    fee_due_day: int = Field(default=10, ge=1, le=28)
    sibling_discount_percent: int = Field(default=0, ge=0, le=100)


class ProfileOut(ProfileIn, ORM):
    campus_id: int
    logo_path: str | None = None
    stamp_path: str | None = None
    principal_signature_path: str | None = None


def _profile(ctx: Ctx) -> SchoolProfile:
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    if p is None:
        p = SchoolProfile(campus_id=ctx.campus_id)
        ctx.db.add(p)
        ctx.db.flush()
    return p


@router.get("/settings/profile", response_model=ProfileOut)
def get_profile(ctx: Ctx = Depends(get_ctx)):
    return _profile(ctx)


@router.put("/settings/profile", response_model=ProfileOut)
def update_profile(body: ProfileIn, ctx: Ctx = Depends(require("settings.edit"))):
    p = _profile(ctx)
    diff = apply_changes(p, body.model_dump())
    audit_ctx(ctx, "update", "school_profile", p.id, "Updated school settings", diff)
    ctx.db.commit()
    return p


_BRANDING = {"logo": "logo_path", "stamp": "stamp_path", "signature": "principal_signature_path"}


@router.post("/settings/files/{kind}", response_model=ProfileOut)
def upload_branding(kind: str, file: UploadFile = File(...),
                    ctx: Ctx = Depends(require("settings.edit"))):
    if kind not in _BRANDING:
        raise HTTPException(404, "Unknown file type")
    p = _profile(ctx)
    rel = save_upload(file, f"branding/{ctx.campus_id}", allowed={"image/png", "image/jpeg"})
    setattr(p, _BRANDING[kind], rel)
    audit_ctx(ctx, "upload", "school_profile", p.id, f"Uploaded {kind}")
    ctx.db.commit()
    return p


@router.get("/settings/files/{kind}")
def get_branding(kind: str, campus_id: int | None = None, ctx: Ctx = Depends(get_ctx)):
    if kind not in _BRANDING:
        raise HTTPException(404, "Unknown file type")
    p = _profile(ctx)
    rel = getattr(p, _BRANDING[kind])
    if not rel:
        raise HTTPException(404, "Not uploaded")
    path = get_settings().upload_dir / rel
    if not path.is_file():
        raise HTTPException(404, "File missing")
    return FileResponse(Path(path))


# ---------------------------------------------------------------- campuses
class CampusIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    address: str | None = None
    phone: str | None = None
    email: str | None = None
    is_active: bool = True


class CampusOut(CampusIn, ORM):
    id: int


@router.get("/campuses", response_model=list[CampusOut])
def list_campuses(ctx: Ctx = Depends(require("campuses.view"))):
    stmt = select(Campus).order_by(Campus.id)
    if ctx.user.campus_id is not None:
        stmt = stmt.where(Campus.id == ctx.user.campus_id)
    return ctx.db.scalars(stmt).all()


@router.post("/campuses", response_model=CampusOut, status_code=201)
def create_campus(body: CampusIn, ctx: Ctx = Depends(require("campuses.create"))):
    if ctx.user.campus_id is not None:
        raise HTTPException(403, "Only organisation-level users can create campuses")
    from app.core.license import campus_limit

    limit = campus_limit()
    if limit is not None and ctx.db.scalar(select(func.count(Campus.id))) >= limit:
        raise HTTPException(403, f"Your license covers {limit} campus{'es' if limit != 1 else ''}. "
                                 "Ask your supplier to extend it before adding another.")
    c = Campus(**body.model_dump())
    ctx.db.add(c)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A campus with this name or code already exists") from None
    ctx.db.add(SchoolProfile(campus_id=c.id, school_name=body.name))
    from app.services.bootstrap import prepare_campus
    prepare_campus(ctx.db, c.id)
    audit_ctx(ctx, "create", "campus", c.id, f"Created campus {c.name}")
    ctx.db.commit()
    return c


@router.put("/campuses/{campus_id}", response_model=CampusOut)
def update_campus(campus_id: int, body: CampusIn, ctx: Ctx = Depends(require("campuses.edit"))):
    c = ctx.db.get(Campus, campus_id)
    if c is None or (ctx.user.campus_id is not None and ctx.user.campus_id != campus_id):
        raise HTTPException(404, "Campus not found")
    diff = apply_changes(c, body.model_dump())
    audit_ctx(ctx, "update", "campus", c.id, f"Updated campus {c.name}", diff)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A campus with this name or code already exists") from None
    return c


# ---------------------------------------------------------------- academic sessions
class SessionIn(BaseModel):
    name: str = Field(min_length=4, max_length=30)
    start_date: date
    end_date: date
    is_current: bool = False

    @model_validator(mode="after")
    def _check(self):
        if self.end_date <= self.start_date:
            raise ValueError("End date must be after start date")
        return self


class SessionOut(SessionIn, ORM):
    id: int


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(ctx: Ctx = Depends(get_ctx)):
    return ctx.db.scalars(select(AcademicSession).where(AcademicSession.campus_id == ctx.campus_id)
                          .order_by(AcademicSession.start_date.desc())).all()


def _set_current(ctx: Ctx, s: AcademicSession) -> None:
    ctx.db.execute(update(AcademicSession)
                   .where(AcademicSession.campus_id == ctx.campus_id, AcademicSession.id != s.id)
                   .values(is_current=False))


@router.post("/sessions", response_model=SessionOut, status_code=201)
def create_session(body: SessionIn, ctx: Ctx = Depends(require("sessions.create"))):
    s = AcademicSession(campus_id=ctx.campus_id, **body.model_dump())
    ctx.db.add(s)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A session with this name already exists") from None
    if s.is_current:
        _set_current(ctx, s)
    audit_ctx(ctx, "create", "academic_session", s.id, f"Created session {s.name}")
    ctx.db.commit()
    return s


@router.put("/sessions/{session_id}", response_model=SessionOut)
def update_session(session_id: int, body: SessionIn, ctx: Ctx = Depends(require("sessions.edit"))):
    s = ctx.db.get(AcademicSession, session_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Session not found")
    diff = apply_changes(s, body.model_dump())
    if s.is_current:
        _set_current(ctx, s)
    audit_ctx(ctx, "update", "academic_session", s.id, f"Updated session {s.name}", diff)
    ctx.db.commit()
    return s


# ---------------------------------------------------------------- classes & sections
class SectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=20)
    capacity: int = Field(default=40, ge=1, le=200)
    room: str | None = Field(default=None, max_length=30)
    class_teacher_id: int | None = None
    is_active: bool = True


class SectionOut(SectionIn, ORM):
    id: int
    class_id: int
    student_count: int = 0
    class_teacher_name: str | None = None


class ClassIn(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    name_ur: str | None = Field(default=None, max_length=50)
    display_order: int = 0
    is_active: bool = True


class ClassOut(ClassIn, ORM):
    id: int
    sections: list[SectionOut] = []
    subject_ids: list[int] = []


def _class_out(ctx: Ctx, c: SchoolClass, counts: dict[int, int], teachers: dict[int, str],
               subj: dict[int, list[int]]) -> ClassOut:
    out = ClassOut.model_validate(c, from_attributes=True)
    out.sections = [
        SectionOut.model_validate(s, from_attributes=True).model_copy(update={
            "student_count": counts.get(s.id, 0),
            "class_teacher_name": teachers.get(s.class_teacher_id) if s.class_teacher_id else None,
        })
        for s in c.sections
    ]
    out.subject_ids = subj.get(c.id, [])
    return out


@router.get("/classes", response_model=list[ClassOut])
def list_classes(include_inactive: bool = False, ctx: Ctx = Depends(require("classes.view"))):
    stmt = select(SchoolClass).where(SchoolClass.campus_id == ctx.campus_id)
    if not include_inactive:
        stmt = stmt.where(SchoolClass.is_active.is_(True))
    classes = ctx.db.scalars(stmt.order_by(SchoolClass.display_order, SchoolClass.id)).all()
    sess = ctx.db.scalar(select(AcademicSession.id).where(
        AcademicSession.campus_id == ctx.campus_id, AcademicSession.is_current.is_(True)))
    counts = dict(ctx.db.execute(
        select(Enrollment.section_id, func.count()).where(
            Enrollment.session_id == sess, Enrollment.status == "active")
        .group_by(Enrollment.section_id)).all()) if sess else {}
    teachers = dict(ctx.db.execute(select(Employee.id, Employee.full_name)
                                   .where(Employee.campus_id == ctx.campus_id)).all())
    subj: dict[int, list[int]] = {}
    for cid, sid in ctx.db.execute(select(ClassSubject.class_id, ClassSubject.subject_id)):
        subj.setdefault(cid, []).append(sid)
    allowed = ctx.allowed_section_ids()
    result = []
    for c in classes:
        out = _class_out(ctx, c, counts, teachers, subj)
        if allowed is not None:
            out.sections = [s for s in out.sections if s.id in allowed]
            if not out.sections:
                continue
        result.append(out)
    return result


@router.post("/classes", response_model=ClassOut, status_code=201)
def create_class(body: ClassIn, ctx: Ctx = Depends(require("classes.create"))):
    c = SchoolClass(campus_id=ctx.campus_id, **body.model_dump())
    ctx.db.add(c)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A class with this name already exists") from None
    audit_ctx(ctx, "create", "class", c.id, f"Created class {c.name}")
    ctx.db.commit()
    ctx.db.refresh(c)
    return _class_out(ctx, c, {}, {}, {})


def _get_class(ctx: Ctx, class_id: int) -> SchoolClass:
    c = ctx.db.get(SchoolClass, class_id)
    if c is None or c.campus_id != ctx.campus_id:
        raise HTTPException(404, "Class not found")
    return c


@router.put("/classes/{class_id}", response_model=ClassOut)
def update_class(class_id: int, body: ClassIn, ctx: Ctx = Depends(require("classes.edit"))):
    c = _get_class(ctx, class_id)
    diff = apply_changes(c, body.model_dump())
    audit_ctx(ctx, "update", "class", c.id, f"Updated class {c.name}", diff)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A class with this name already exists") from None
    return _class_out(ctx, c, {}, {}, {})


@router.delete("/classes/{class_id}", status_code=204)
def delete_class(class_id: int, ctx: Ctx = Depends(require("classes.delete"))):
    c = _get_class(ctx, class_id)
    used = ctx.db.scalar(select(func.count()).select_from(Enrollment).join(Section)
                         .where(Section.class_id == c.id))
    if used:
        # Keep history intact: deactivate instead of deleting.
        c.is_active = False
        audit_ctx(ctx, "deactivate", "class", c.id, f"Deactivated class {c.name} (has history)")
    else:
        for s in list(c.sections):
            ctx.db.delete(s)
        ctx.db.delete(c)
        audit_ctx(ctx, "delete", "class", class_id, f"Deleted class {c.name}")
    ctx.db.commit()


class ClassSubjectsIn(BaseModel):
    subject_ids: list[int]


@router.put("/classes/{class_id}/subjects", status_code=204)
def set_class_subjects(class_id: int, body: ClassSubjectsIn,
                       ctx: Ctx = Depends(require("classes.edit"))):
    c = _get_class(ctx, class_id)
    valid = set(ctx.db.scalars(select(Subject.id).where(Subject.campus_id == ctx.campus_id,
                                                        Subject.id.in_(body.subject_ids))))
    if valid != set(body.subject_ids):
        raise HTTPException(422, "One or more subjects are invalid")
    existing = {cs.subject_id: cs for cs in ctx.db.scalars(
        select(ClassSubject).where(ClassSubject.class_id == c.id))}
    for sid, cs in existing.items():
        if sid not in valid:
            ctx.db.delete(cs)
    for sid in valid - existing.keys():
        ctx.db.add(ClassSubject(class_id=c.id, subject_id=sid))
    audit_ctx(ctx, "update", "class_subjects", c.id, f"Set subjects for {c.name}",
              {"subject_ids": sorted(valid)})
    ctx.db.commit()


def _validate_teacher(ctx: Ctx, emp_id: int | None) -> None:
    if emp_id is None:
        return
    emp = ctx.db.get(Employee, emp_id)
    if emp is None or emp.campus_id != ctx.campus_id or emp.deleted_at is not None:
        raise HTTPException(422, "Class teacher not found")


@router.post("/classes/{class_id}/sections", response_model=SectionOut, status_code=201)
def create_section(class_id: int, body: SectionIn, ctx: Ctx = Depends(require("classes.create"))):
    c = _get_class(ctx, class_id)
    _validate_teacher(ctx, body.class_teacher_id)
    s = Section(campus_id=ctx.campus_id, class_id=c.id, **body.model_dump())
    ctx.db.add(s)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, f"Section {body.name} already exists in {c.name}") from None
    audit_ctx(ctx, "create", "section", s.id, f"Created section {c.name}-{s.name}")
    ctx.db.commit()
    return SectionOut.model_validate(s, from_attributes=True)


@router.put("/sections/{section_id}", response_model=SectionOut)
def update_section(section_id: int, body: SectionIn, ctx: Ctx = Depends(require("classes.edit"))):
    s = ctx.db.get(Section, section_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Section not found")
    _validate_teacher(ctx, body.class_teacher_id)
    diff = apply_changes(s, body.model_dump())
    audit_ctx(ctx, "update", "section", s.id, f"Updated section {s.label}", diff)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Duplicate section name in this class") from None
    return SectionOut.model_validate(s, from_attributes=True)


@router.delete("/sections/{section_id}", status_code=204)
def delete_section(section_id: int, ctx: Ctx = Depends(require("classes.delete"))):
    s = ctx.db.get(Section, section_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Section not found")
    if ctx.db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.section_id == s.id)):
        s.is_active = False
        audit_ctx(ctx, "deactivate", "section", s.id, f"Deactivated section {s.label} (has history)")
    else:
        ctx.db.delete(s)
        audit_ctx(ctx, "delete", "section", section_id, f"Deleted section {s.label}")
    ctx.db.commit()


# ---------------------------------------------------------------- subjects
class SubjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    name_ur: str | None = Field(default=None, max_length=80)
    code: str = Field(min_length=1, max_length=20)
    is_active: bool = True


class SubjectOut(SubjectIn, ORM):
    id: int


@router.get("/subjects", response_model=list[SubjectOut])
def list_subjects(ctx: Ctx = Depends(require("subjects.view"))):
    return ctx.db.scalars(select(Subject).where(Subject.campus_id == ctx.campus_id)
                          .order_by(Subject.name)).all()


@router.post("/subjects", response_model=SubjectOut, status_code=201)
def create_subject(body: SubjectIn, ctx: Ctx = Depends(require("subjects.create"))):
    s = Subject(campus_id=ctx.campus_id, **body.model_dump())
    ctx.db.add(s)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A subject with this code already exists") from None
    audit_ctx(ctx, "create", "subject", s.id, f"Created subject {s.name}")
    ctx.db.commit()
    return s


@router.put("/subjects/{subject_id}", response_model=SubjectOut)
def update_subject(subject_id: int, body: SubjectIn, ctx: Ctx = Depends(require("subjects.edit"))):
    s = ctx.db.get(Subject, subject_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Subject not found")
    diff = apply_changes(s, body.model_dump())
    audit_ctx(ctx, "update", "subject", s.id, f"Updated subject {s.name}", diff)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A subject with this code already exists") from None
    return s


# ---------------------------------------------------------------- fee categories
class FeeCategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    discount_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    description: str | None = None


class FeeCategoryOut(FeeCategoryIn, ORM):
    id: int


@router.get("/fee-categories", response_model=list[FeeCategoryOut])
def list_fee_categories(ctx: Ctx = Depends(get_ctx)):
    return ctx.db.scalars(select(FeeCategory).where(FeeCategory.campus_id == ctx.campus_id)
                          .order_by(FeeCategory.name)).all()


@router.post("/fee-categories", response_model=FeeCategoryOut, status_code=201)
def create_fee_category(body: FeeCategoryIn, ctx: Ctx = Depends(require("fees.create"))):
    fc = FeeCategory(campus_id=ctx.campus_id, **body.model_dump())
    ctx.db.add(fc)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Category already exists") from None
    audit_ctx(ctx, "create", "fee_category", fc.id, f"Created fee category {fc.name}")
    ctx.db.commit()
    return fc
