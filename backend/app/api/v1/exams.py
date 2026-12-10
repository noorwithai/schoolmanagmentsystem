"""Examinations: exam types, grading scales, exams & date sheets, marks entry, grace marks,
compilation, approval and publication, results, analysis, report cards and annual results."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from app.api.deps import Ctx, require, require_any
from app.models import (
    AcademicSession,
    ClassSubject,
    Exam,
    ExamMark,
    ExamPaper,
    ExamResult,
    ExamType,
    GradeBand,
    GradingScale,
    SchoolClass,
    SchoolProfile,
    Section,
    Student,
    Subject,
)
from app.services import exams as svc
from app.services.common import apply_changes, audit_ctx

router = APIRouter(prefix="/exams", tags=["exams"])

TIME_RE = r"^([01]\d|2[0-3]):[0-5]\d$"
MarkVal = Decimal | None


def _s(v) -> str | None:
    return None if v is None else str(svc.q2(v))


def _exam(ctx: Ctx, exam_id: int) -> Exam:
    e = ctx.db.get(Exam, exam_id)
    if e is None or e.campus_id != ctx.campus_id:
        raise HTTPException(404, "Exam not found")
    return e


def _section_in_exam(ctx: Ctx, exam: Exam, section_id: int) -> Section:
    sec = ctx.ensure_section_access(section_id)
    if sec.class_id not in svc.exam_classes(exam):
        raise HTTPException(422, "This class has no papers in the exam")
    return sec


def base_url(ctx: Ctx, request: Request) -> str:
    """QR codes point here. A school can set a public address in Settings so phones outside
    the school network can open the verification page."""
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    custom = ((p.extra or {}).get("verification_base_url") if p else None) or ""
    return custom.rstrip("/") or str(request.base_url).rstrip("/")


def report_card_settings(ctx: Ctx) -> dict:
    from app.services.document_pdf import REPORT_CARD_DEFAULTS
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    return {**REPORT_CARD_DEFAULTS, **(((p.extra or {}).get("report_card") or {}) if p else {})}


def _pdf(data: bytes, name: str) -> Response:
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


# ---------------------------------------------------------------- exam types
class ExamTypeIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    name_ur: str | None = Field(default=None, max_length=80)
    code: str | None = Field(default=None, max_length=20, pattern=r"^[A-Za-z0-9_]+$")
    display_order: int = 50
    is_active: bool = True


def _type_out(t: ExamType) -> dict:
    return {"id": t.id, "code": t.code, "name": t.name, "name_ur": t.name_ur, "display_order": t.display_order,
            "is_system": t.is_system, "is_active": t.is_active}


@router.get("/types")
def list_types(ctx: Ctx = Depends(require_any("exams.view", "marks.view"))):
    svc.ensure_defaults(ctx.db, ctx.campus_id)
    rows = ctx.db.scalars(select(ExamType).where(ExamType.campus_id == ctx.campus_id)
                          .order_by(ExamType.display_order, ExamType.name))
    ctx.db.commit()
    return [_type_out(t) for t in rows]


@router.post("/types", status_code=201)
def create_type(body: ExamTypeIn, ctx: Ctx = Depends(require("exams.create"))):
    code = (body.code or "".join(c for c in body.name.upper().replace(" ", "_") if c.isalnum() or c == "_"))[:20]
    if ctx.db.scalar(select(ExamType.id).where(ExamType.campus_id == ctx.campus_id,
                                               (ExamType.code == code) | (func.lower(ExamType.name) == body.name.lower()))):
        raise HTTPException(409, "An exam type with this name or code already exists")
    t = ExamType(campus_id=ctx.campus_id, code=code, name=body.name.strip(), name_ur=body.name_ur,
                 display_order=body.display_order, is_active=body.is_active)
    ctx.db.add(t)
    ctx.db.flush()
    audit_ctx(ctx, "create", "exam_type", t.id, f"Exam type {t.name}")
    ctx.db.commit()
    return _type_out(t)


@router.put("/types/{type_id}")
def update_type(type_id: int, body: ExamTypeIn, ctx: Ctx = Depends(require("exams.edit"))):
    t = ctx.db.get(ExamType, type_id)
    if t is None or t.campus_id != ctx.campus_id:
        raise HTTPException(404, "Exam type not found")
    if ctx.db.scalar(select(ExamType.id).where(ExamType.campus_id == ctx.campus_id, ExamType.id != t.id,
                                               func.lower(ExamType.name) == body.name.lower())):
        raise HTTPException(409, "An exam type with this name already exists")
    diff = apply_changes(t, {"name": body.name.strip(), "name_ur": body.name_ur, "display_order": body.display_order,
                             "is_active": body.is_active})
    if diff:
        audit_ctx(ctx, "update", "exam_type", t.id, f"Exam type {t.name}", diff)
    ctx.db.commit()
    return _type_out(t)


# ---------------------------------------------------------------- grading scales
class BandIn(BaseModel):
    min_percent: Decimal = Field(ge=0, le=100)
    grade: str = Field(min_length=1, max_length=5)
    gpa: Decimal | None = Field(default=None, ge=0, le=5)
    remark: str | None = Field(default=None, max_length=80)
    is_fail: bool = False


class ScaleIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    is_default: bool = False
    is_active: bool = True
    bands: list[BandIn] = Field(min_length=1, max_length=20)


def _scale_out(s: GradingScale, used: int = 0) -> dict:
    return {"id": s.id, "name": s.name, "is_default": s.is_default, "is_active": s.is_active, "used_by": used,
            "gpa": all(b.gpa is not None for b in s.bands),
            "bands": [{"id": b.id, "min_percent": _s(b.min_percent), "grade": b.grade, "gpa": _s(b.gpa),
                       "remark": b.remark, "is_fail": b.is_fail} for b in s.bands]}


def _scale(ctx: Ctx, scale_id: int) -> GradingScale:
    s = ctx.db.get(GradingScale, scale_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Grading scale not found")
    return s


@router.get("/grading-scales")
def list_scales(ctx: Ctx = Depends(require("exams.view"))):
    svc.ensure_defaults(ctx.db, ctx.campus_id)
    used = dict(ctx.db.execute(select(Exam.grading_scale_id, func.count()).where(Exam.campus_id == ctx.campus_id)
                               .group_by(Exam.grading_scale_id)).all())
    rows = ctx.db.scalars(select(GradingScale).where(GradingScale.campus_id == ctx.campus_id).order_by(GradingScale.name))
    ctx.db.commit()
    return [_scale_out(s, used.get(s.id, 0)) for s in rows]


def _apply_scale(ctx: Ctx, s: GradingScale, body: ScaleIn) -> None:
    svc.validate_bands([(b.min_percent, b.grade.strip()) for b in body.bands])
    if ctx.db.scalar(select(GradingScale.id).where(GradingScale.campus_id == ctx.campus_id, GradingScale.id != (s.id or 0),
                                                   func.lower(GradingScale.name) == body.name.lower())):
        raise HTTPException(409, "A grading scale with this name already exists")
    s.name, s.is_active = body.name.strip(), body.is_active or body.is_default
    if body.is_default:
        for other in ctx.db.scalars(select(GradingScale).where(GradingScale.campus_id == ctx.campus_id)):
            other.is_default = other is s
        s.is_default = True
    elif s.is_default:
        raise HTTPException(422, "Make another scale the default first")
    s.bands.clear()
    ctx.db.flush()
    s.bands.extend(GradeBand(min_percent=b.min_percent, grade=b.grade.strip(), gpa=b.gpa, remark=b.remark,
                             is_fail=b.is_fail) for b in body.bands)
    ctx.db.flush()
    ctx.db.refresh(s)


@router.post("/grading-scales", status_code=201)
def create_scale(body: ScaleIn, ctx: Ctx = Depends(require("settings.edit"))):
    s = GradingScale(campus_id=ctx.campus_id, name=body.name, is_default=False)
    ctx.db.add(s)
    ctx.db.flush()
    _apply_scale(ctx, s, body)
    audit_ctx(ctx, "create", "grading_scale", s.id, f"Grading scale {s.name}",
              {"bands": [None, [f"{b.grade}>={b.min_percent}" for b in body.bands]]})
    ctx.db.commit()
    return _scale_out(s)


@router.put("/grading-scales/{scale_id}")
def update_scale(scale_id: int, body: ScaleIn, ctx: Ctx = Depends(require("settings.edit"))):
    s = _scale(ctx, scale_id)
    before = [f"{b.grade}>={_s(b.min_percent)}" for b in s.bands]
    _apply_scale(ctx, s, body)
    audit_ctx(ctx, "update", "grading_scale", s.id, f"Grading scale {s.name} (results already compiled keep "
                                                    "their grades until recompiled)",
              {"bands": [before, [f"{b.grade}>={_s(b.min_percent)}" for b in s.bands]]})
    ctx.db.commit()
    return _scale_out(s)


@router.delete("/grading-scales/{scale_id}", status_code=204)
def delete_scale(scale_id: int, ctx: Ctx = Depends(require("settings.edit"))):
    s = _scale(ctx, scale_id)
    if s.is_default:
        raise HTTPException(409, "The default scale cannot be deleted")
    if ctx.db.scalar(select(Exam.id).where(Exam.grading_scale_id == s.id)):
        raise HTTPException(409, "This scale is used by an exam; mark it inactive instead")
    audit_ctx(ctx, "delete", "grading_scale", s.id, f"Grading scale {s.name}")
    ctx.db.delete(s)
    ctx.db.commit()


# ---------------------------------------------------------------- report card settings
class ReportCardSettings(BaseModel):
    orientation: str = Field(default="portrait", pattern="^(portrait|landscape)$")
    title: str = Field(default="Result Card", min_length=2, max_length=60)
    show_photo: bool = True
    show_components: bool = True
    show_subject_position: bool = False
    show_gpa: bool = True
    show_class_position: bool = True
    show_attendance: bool = True
    show_grade_scale: bool = True


@router.get("/report-card-settings")
def get_rc_settings(ctx: Ctx = Depends(require("exams.view"))):
    return report_card_settings(ctx)


@router.put("/report-card-settings")
def put_rc_settings(body: ReportCardSettings, ctx: Ctx = Depends(require("settings.edit"))):
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    if p is None:
        raise HTTPException(409, "Set up the school profile first")
    before = (p.extra or {}).get("report_card")
    p.extra = {**(p.extra or {}), "report_card": body.model_dump()}
    audit_ctx(ctx, "update", "report_card_settings", p.id, "Report card template", {"report_card": [before, body.model_dump()]})
    ctx.db.commit()
    return report_card_settings(ctx)


# ---------------------------------------------------------------- exams
class ExamIn(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    exam_type_id: int
    session_id: int | None = None
    grading_scale_id: int | None = None
    start_date: date
    end_date: date
    attendance_from: date | None = None
    pass_percent: Decimal = Field(default=Decimal("33"), ge=0, le=100)
    max_grace_marks: Decimal = Field(default=Decimal("5"), ge=0, le=100)
    rank_failed: bool = False
    notes: str | None = Field(default=None, max_length=300)
    # create papers for every subject of these classes (blank date sheet to fill in)
    class_ids: list[int] = Field(default_factory=list)
    theory_max: Decimal = Field(default=Decimal("100"), gt=0, le=1000)


def _exam_summary(ctx: Ctx, e: Exam, counts: dict | None = None) -> dict:
    return {"id": e.id, "name": e.name, "exam_type_id": e.exam_type_id, "exam_type": e.exam_type.name,
            "session_id": e.session_id, "grading_scale_id": e.grading_scale_id, "start_date": e.start_date,
            "end_date": e.end_date, "attendance_from": e.attendance_from, "pass_percent": _s(e.pass_percent),
            "max_grace_marks": _s(e.max_grace_marks), "rank_failed": e.rank_failed, "status": e.status,
            "notes": e.notes, "classes": len(svc.exam_classes(e)), "papers": len(e.papers),
            "compiled_at": e.compiled_at, "approved_at": e.approved_at, "published_at": e.published_at,
            "compiled_by_id": e.compiled_by_id, "approved_by_id": e.approved_by_id,
            **(counts or {})}


@router.get("")
def list_exams(session_id: int | None = None, status: str | None = None,
               ctx: Ctx = Depends(require_any("exams.view", "marks.view"))):
    svc.ensure_defaults(ctx.db, ctx.campus_id)
    sid = session_id or ctx.current_session().id
    stmt = select(Exam).where(Exam.campus_id == ctx.campus_id, Exam.session_id == sid)
    if status:
        stmt = stmt.where(Exam.status == status)
    exams = list(ctx.db.scalars(stmt.order_by(Exam.start_date.desc(), Exam.id.desc())))
    res = dict(ctx.db.execute(select(ExamResult.exam_id, func.count()).where(
        ExamResult.exam_id.in_([e.id for e in exams])).group_by(ExamResult.exam_id)).all()) if exams else {}
    passed = dict(ctx.db.execute(select(ExamResult.exam_id, func.count()).where(
        ExamResult.exam_id.in_([e.id for e in exams]), ExamResult.result == "pass").group_by(ExamResult.exam_id)).all()) if exams else {}
    allowed = ctx.allowed_section_ids()
    if allowed is not None:  # teachers see exams that include one of their classes
        classes = set(ctx.db.scalars(select(Section.class_id).where(Section.id.in_(allowed)))) if allowed else set()
        exams = [e for e in exams if set(svc.exam_classes(e)) & classes]
    ctx.db.commit()
    return [_exam_summary(ctx, e, {"results": res.get(e.id, 0), "passed": passed.get(e.id, 0)}) for e in exams]


def _create_papers(ctx: Ctx, exam: Exam, class_ids: list[int], theory_max: Decimal) -> int:
    have = {(p.class_id, p.subject_id) for p in exam.papers}
    n = 0
    for cid in class_ids:
        cls = ctx.db.get(SchoolClass, cid)
        if cls is None or cls.campus_id != ctx.campus_id:
            raise HTTPException(404, "Class not found")
        subj = list(ctx.db.scalars(select(ClassSubject.subject_id).where(ClassSubject.class_id == cid)))
        if not subj:
            raise HTTPException(422, f"{cls.name} has no subjects. Assign subjects to the class first.")
        for sid in subj:
            if (cid, sid) not in have:
                exam.papers.append(ExamPaper(class_id=cid, subject_id=sid, theory_max=theory_max, practical_max=0,
                                             oral_max=0, pass_marks=svc.q2(theory_max * exam.pass_percent / 100)))
                n += 1
    ctx.db.flush()
    return n


@router.post("", status_code=201)
def create_exam(body: ExamIn, ctx: Ctx = Depends(require("exams.create"))):
    svc.ensure_defaults(ctx.db, ctx.campus_id)
    sess = ctx.db.get(AcademicSession, body.session_id) if body.session_id else ctx.current_session()
    if sess is None or sess.campus_id != ctx.campus_id:
        raise HTTPException(404, "Session not found")
    et = ctx.db.get(ExamType, body.exam_type_id)
    if et is None or et.campus_id != ctx.campus_id or not et.is_active:
        raise HTTPException(422, "Choose an active exam type")
    scale = _scale(ctx, body.grading_scale_id) if body.grading_scale_id else svc.default_scale(ctx.db, ctx.campus_id)
    if body.end_date < body.start_date:
        raise HTTPException(422, "The end date is before the start date")
    if ctx.db.scalar(select(Exam.id).where(Exam.campus_id == ctx.campus_id, Exam.session_id == sess.id,
                                           func.lower(Exam.name) == body.name.strip().lower())):
        raise HTTPException(409, "An exam with this name already exists in the session")
    e = Exam(campus_id=ctx.campus_id, session_id=sess.id, exam_type_id=et.id, grading_scale_id=scale.id,
             name=body.name.strip(), start_date=body.start_date, end_date=body.end_date,
             attendance_from=body.attendance_from, pass_percent=body.pass_percent, max_grace_marks=body.max_grace_marks,
             rank_failed=body.rank_failed, notes=body.notes, created_by_id=ctx.user.id, status="open")
    ctx.db.add(e)
    ctx.db.flush()
    n = _create_papers(ctx, e, body.class_ids, body.theory_max) if body.class_ids else 0
    audit_ctx(ctx, "create", "exam", e.id, f"Exam {e.name} with {n} paper(s)")
    ctx.db.commit()
    return detail(e.id, ctx)


@router.get("/{exam_id}")
def detail(exam_id: int, ctx: Ctx = Depends(require_any("exams.view", "marks.view"))):
    e = _exam(ctx, exam_id)
    subjects = dict(ctx.db.execute(select(Subject.id, Subject.name)).all())
    classes = {c.id: c for c in ctx.db.scalars(select(SchoolClass).where(SchoolClass.id.in_(svc.exam_classes(e))))} \
        if e.papers else {}
    sections = [{"id": s.id, "class_id": s.class_id, "label": s.label} for s in svc.exam_sections(ctx.db, e)]
    allowed = ctx.allowed_section_ids()
    if allowed is not None:
        sections = [s for s in sections if s["id"] in allowed]
    scale = ctx.db.get(GradingScale, e.grading_scale_id)
    return {**_exam_summary(ctx, e), "grading_scale": scale.name if scale else None,
            "classes_detail": [{"id": c.id, "name": c.name, "display_order": c.display_order}
                               for c in sorted(classes.values(), key=lambda c: c.display_order)],
            "sections": sections, "papers_detail": [svc.paper_dict(p, subjects) for p in e.papers]}


class ExamEdit(BaseModel):
    name: str = Field(min_length=3, max_length=150)
    exam_type_id: int
    grading_scale_id: int
    start_date: date
    end_date: date
    attendance_from: date | None = None
    pass_percent: Decimal = Field(ge=0, le=100)
    max_grace_marks: Decimal = Field(ge=0, le=100)
    rank_failed: bool = False
    notes: str | None = Field(default=None, max_length=300)


@router.put("/{exam_id}")
def update_exam(exam_id: int, body: ExamEdit, ctx: Ctx = Depends(require("exams.edit"))):
    e = _exam(ctx, exam_id)
    ctx.db.refresh(e, with_for_update=True)
    if e.status != "open":
        raise HTTPException(409, "Reopen the exam to change its settings; compiled results depend on them")
    if body.end_date < body.start_date:
        raise HTTPException(422, "The end date is before the start date")
    et = ctx.db.get(ExamType, body.exam_type_id)
    if et is None or et.campus_id != ctx.campus_id:
        raise HTTPException(422, "Choose an exam type")
    _scale(ctx, body.grading_scale_id)
    if ctx.db.scalar(select(Exam.id).where(Exam.campus_id == ctx.campus_id, Exam.session_id == e.session_id,
                                           Exam.id != e.id, func.lower(Exam.name) == body.name.strip().lower())):
        raise HTTPException(409, "An exam with this name already exists in the session")
    diff = apply_changes(e, {**body.model_dump(), "name": body.name.strip()})
    if diff:
        audit_ctx(ctx, "update", "exam", e.id, f"Exam {e.name}", diff)
    ctx.db.commit()
    return detail(e.id, ctx)


@router.delete("/{exam_id}", status_code=204)
def delete_exam(exam_id: int, ctx: Ctx = Depends(require("exams.delete"))):
    e = _exam(ctx, exam_id)
    ctx.db.refresh(e, with_for_update=True)
    if e.status != "open":
        raise HTTPException(409, "Only an open exam with no results can be deleted")
    ids = [p.id for p in e.papers]
    if ids and ctx.db.scalar(select(ExamMark.id).where(ExamMark.paper_id.in_(ids)).limit(1)):
        raise HTTPException(409, "Marks have been entered for this exam; it cannot be deleted")
    audit_ctx(ctx, "delete", "exam", e.id, f"Exam {e.name}")
    ctx.db.delete(e)
    ctx.db.commit()


# ---------------------------------------------------------------- papers (date sheet)
class PaperIn(BaseModel):
    subject_id: int
    paper_date: date | None = None
    start_time: str | None = Field(default=None, pattern=TIME_RE)
    end_time: str | None = Field(default=None, pattern=TIME_RE)
    venue: str | None = Field(default=None, max_length=60)
    theory_max: Decimal = Field(ge=0, le=1000)
    practical_max: Decimal = Field(default=Decimal("0"), ge=0, le=1000)
    oral_max: Decimal = Field(default=Decimal("0"), ge=0, le=1000)
    pass_marks: Decimal = Field(ge=0, le=3000)

    @field_validator("start_time", "end_time", "venue", mode="before")
    @classmethod
    def _blank(cls, v):
        return v or None


class PapersIn(BaseModel):
    class_id: int
    papers: list[PaperIn] = Field(max_length=40)


@router.put("/{exam_id}/papers")
def set_papers(exam_id: int, body: PapersIn, ctx: Ctx = Depends(require("exams.edit"))):
    """Replace the date sheet of one class. A paper that already has marks can be edited but not removed,
    and its maximum marks cannot drop below marks already entered."""
    e = _exam(ctx, exam_id)
    ctx.db.refresh(e, with_for_update=True)
    if e.status != "open":
        raise HTTPException(409, "Reopen the exam to change the date sheet")
    cls = ctx.db.get(SchoolClass, body.class_id)
    if cls is None or cls.campus_id != ctx.campus_id:
        raise HTTPException(404, "Class not found")
    valid = set(ctx.db.scalars(select(ClassSubject.subject_id).where(ClassSubject.class_id == cls.id)))
    seen: set[int] = set()
    for p in body.papers:
        if p.subject_id not in valid:
            raise HTTPException(422, f"Subject {p.subject_id} is not taught in {cls.name}")
        if p.subject_id in seen:
            raise HTTPException(422, "A subject is listed twice")
        seen.add(p.subject_id)
        total = p.theory_max + p.practical_max + p.oral_max
        if total <= 0:
            raise HTTPException(422, "Every paper needs maximum marks")
        if p.pass_marks > total:
            raise HTTPException(422, "Passing marks cannot exceed the maximum marks")
        if p.paper_date and not (e.start_date <= p.paper_date <= e.end_date):
            raise HTTPException(422, f"Paper date {p.paper_date} is outside the exam dates")
        if p.start_time and p.end_time and p.end_time <= p.start_time:
            raise HTTPException(422, "A paper ends before it starts")
    current = {p.subject_id: p for p in e.papers if p.class_id == cls.id}
    removed = [p for sid, p in current.items() if sid not in seen]
    for p in removed:
        if ctx.db.scalar(select(ExamMark.id).where(ExamMark.paper_id == p.id).limit(1)):
            name = ctx.db.get(Subject, p.subject_id).name
            raise HTTPException(409, f"{name} already has marks entered and cannot be removed")
    changes = []
    for p in body.papers:
        paper = current.get(p.subject_id)
        if paper is None:
            paper = ExamPaper(class_id=cls.id, subject_id=p.subject_id)
            e.papers.append(paper)
            changes.append(f"+{p.subject_id}")
        else:
            for col, mx in (("theory", p.theory_max), ("practical", p.practical_max), ("oral", p.oral_max)):
                top = ctx.db.scalar(select(func.max(getattr(ExamMark, col))).where(ExamMark.paper_id == paper.id))
                if top is not None and Decimal(top) > mx:
                    raise HTTPException(409, f"{col.title()} maximum cannot be lower than marks already entered ({top})")
            if paper.total_max != p.theory_max + p.practical_max + p.oral_max:
                changes.append(f"{p.subject_id}: max {paper.total_max}->{p.theory_max + p.practical_max + p.oral_max}")
        for k, v in p.model_dump(exclude={"subject_id"}).items():
            setattr(paper, k, v)
    for p in removed:
        e.papers.remove(p)
        changes.append(f"-{p.subject_id}")
    ctx.db.flush()
    audit_ctx(ctx, "update", "exam_papers", e.id, f"Date sheet of {cls.name} in {e.name}",
              {"papers": [None, changes]} if changes else None)
    ctx.db.commit()
    return detail(e.id, ctx)


class GenerateIn(BaseModel):
    class_ids: list[int] = Field(min_length=1)
    theory_max: Decimal = Field(default=Decimal("100"), gt=0, le=1000)


@router.post("/{exam_id}/papers/generate")
def generate_papers(exam_id: int, body: GenerateIn, ctx: Ctx = Depends(require("exams.edit"))):
    e = _exam(ctx, exam_id)
    ctx.db.refresh(e, with_for_update=True)
    if e.status != "open":
        raise HTTPException(409, "Reopen the exam to change the date sheet")
    n = _create_papers(ctx, e, body.class_ids, body.theory_max)
    audit_ctx(ctx, "update", "exam_papers", e.id, f"Added {n} paper(s) to {e.name}")
    ctx.db.commit()
    return detail(e.id, ctx)


# ---------------------------------------------------------------- marks
@router.get("/{exam_id}/progress")
def progress(exam_id: int, ctx: Ctx = Depends(require("marks.view"))):
    """Marks entry status per section and subject."""
    e = _exam(ctx, exam_id)
    allowed = ctx.allowed_section_ids()
    subjects = dict(ctx.db.execute(select(Subject.id, Subject.name)).all())
    out = []
    for sec in svc.exam_sections(ctx.db, e):
        if allowed is not None and sec.id not in allowed:
            continue
        on_roll = [s.id for _, s in svc.roster(ctx.db, sec.id, e.session_id)]
        optional = svc.optional_subjects(ctx.db, sec.class_id)
        papers = [p for p in e.papers if p.class_id == sec.class_id]
        counts = dict(ctx.db.execute(select(ExamMark.paper_id, func.count()).where(
            ExamMark.paper_id.in_([p.id for p in papers]), ExamMark.student_id.in_(on_roll))
            .group_by(ExamMark.paper_id)).all()) if papers and on_roll else {}
        out.append({"section_id": sec.id, "section": sec.label, "class_id": sec.class_id, "students": len(on_roll),
                    "subjects": [{"subject_id": p.subject_id, "subject": subjects.get(p.subject_id),
                                  "entered": counts.get(p.id, 0), "optional": p.subject_id in optional,
                                  "can_enter": svc.can_enter(ctx, e, sec, p.subject_id)} for p in papers]})
    return out


@router.get("/{exam_id}/marks")
def get_marks(exam_id: int, section_id: int, subject_id: int, ctx: Ctx = Depends(require("marks.view"))):
    e = _exam(ctx, exam_id)
    sec = _section_in_exam(ctx, e, section_id)
    paper = svc.paper_for(e, sec.class_id, subject_id)
    out = svc.marksheet(ctx.db, e, sec, paper)
    out["subject"] = ctx.db.get(Subject, subject_id).name
    out["section"] = sec.label
    out["can_edit"] = e.status == "open" and ctx.has("marks.create") and svc.can_enter(ctx, e, sec, subject_id)
    out["can_grace"] = e.status == "open" and ctx.has("marks.approve")
    out["max_grace"] = _s(e.max_grace_marks)
    return out


class MarkRow(BaseModel):
    student_id: int
    theory: MarkVal = None
    practical: MarkVal = None
    oral: MarkVal = None
    is_absent: bool = False
    remarks: str | None = Field(default=None, max_length=100)


class MarksIn(BaseModel):
    section_id: int
    subject_id: int
    rows: list[MarkRow] = Field(max_length=300)


@router.put("/{exam_id}/marks")
def put_marks(exam_id: int, body: MarksIn, ctx: Ctx = Depends(require("marks.create"))):
    e = _exam(ctx, exam_id)
    sec = _section_in_exam(ctx, e, body.section_id)
    if not svc.can_enter(ctx, e, sec, body.subject_id):
        raise HTTPException(403, "You are not assigned to teach this subject in this section")
    paper = svc.paper_for(e, sec.class_id, body.subject_id)
    had = set(ctx.db.scalars(select(ExamMark.student_id).where(ExamMark.paper_id == paper.id)))
    res = svc.save_marks(ctx.db, e, sec, paper, [r.model_dump() for r in body.rows], ctx.user.id)
    edited = [c for c in res["changed"] if int(c.split(":")[0]) in had]
    if edited and not ctx.has("marks.edit"):
        raise HTTPException(403, "Changing marks that were already entered needs permission to edit marks")
    if res["changed"]:
        subject = ctx.db.get(Subject, body.subject_id).name
        audit_ctx(ctx, "update", "exam_marks", paper.id, f"Marks: {e.name}, {sec.label}, {subject} "
                                                         f"({len(res['changed'])} changed)",
                  {"marks": [None, res["changed"][:200]]})
    ctx.db.commit()
    return {"saved": res["saved"], "cleared": res["cleared"], "changed": len(res["changed"])}


class GraceIn(BaseModel):
    section_id: int
    subject_id: int
    student_id: int
    grace: Decimal = Field(ge=0, le=100)
    reason: str | None = Field(default=None, max_length=200)


@router.put("/{exam_id}/grace")
def put_grace(exam_id: int, body: GraceIn, ctx: Ctx = Depends(require("marks.approve"))):
    e = _exam(ctx, exam_id)
    sec = _section_in_exam(ctx, e, body.section_id)
    paper = svc.paper_for(e, sec.class_id, body.subject_id)
    if body.student_id not in {s.id for _, s in svc.roster(ctx.db, sec.id, e.session_id)}:
        raise HTTPException(422, "The student is not on the roll of this section")
    old = ctx.db.scalar(select(ExamMark.grace).where(ExamMark.paper_id == paper.id, ExamMark.student_id == body.student_id))
    m = svc.set_grace(ctx.db, e, paper, body.student_id, body.grace, body.reason, ctx.user.id)
    st = ctx.db.get(Student, body.student_id)
    audit_ctx(ctx, "approve", "grace_marks", m.id, f"Grace marks for {st.full_name} in "
                                                   f"{ctx.db.get(Subject, body.subject_id).name} ({e.name})",
              {"grace": [_s(old), _s(m.grace)], "reason": [None, m.grace_reason]})
    ctx.db.commit()
    return {"student_id": m.student_id, "grace": _s(m.grace), "grace_reason": m.grace_reason, "obtained": _s(m.obtained)}


# ---------------------------------------------------------------- workflow
class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class PublishIn(BaseModel):
    notify: bool = True


@router.get("/{exam_id}/missing")
def missing(exam_id: int, ctx: Ctx = Depends(require("exams.view"))):
    return svc.missing_marks(ctx.db, _exam(ctx, exam_id))


@router.post("/{exam_id}/compile")
def compile_(exam_id: int, ctx: Ctx = Depends(require("exams.edit"))):
    e = _exam(ctx, exam_id)
    res = svc.compile_exam(ctx.db, e, ctx.user.id)
    audit_ctx(ctx, "compile", "exam", e.id, f"Compiled {e.name}: {res['passed']}/{res['students']} passed")
    ctx.db.commit()
    return {**res, "status": e.status}


@router.post("/{exam_id}/approve")
def approve(exam_id: int, ctx: Ctx = Depends(require("exams.approve"))):
    e = _exam(ctx, exam_id)
    svc.approve_exam(ctx.db, e, ctx.user.id)
    audit_ctx(ctx, "approve", "exam", e.id, f"Approved result of {e.name}")
    ctx.db.commit()
    return {"status": e.status}


@router.post("/{exam_id}/publish")
def publish(exam_id: int, body: PublishIn, ctx: Ctx = Depends(require("exams.approve"))):
    e = _exam(ctx, exam_id)
    queued = svc.publish_exam(ctx.db, e, ctx.user.id, body.notify)
    audit_ctx(ctx, "publish", "exam", e.id, f"Published result of {e.name}; {queued} message(s) queued")
    ctx.db.commit()
    return {"status": e.status, "queued": queued}


@router.post("/{exam_id}/reopen")
def reopen(exam_id: int, body: ReasonIn, ctx: Ctx = Depends(require("exams.approve"))):
    e = _exam(ctx, exam_id)
    was = svc.reopen_exam(ctx.db, e)
    audit_ctx(ctx, "reopen", "exam", e.id, f"Reopened {e.name} (was {was}): {body.reason}",
              {"status": [was, "open"], "reason": [None, body.reason]})
    ctx.db.commit()
    return {"status": e.status}


# ---------------------------------------------------------------- results
def _results(ctx: Ctx, e: Exam, section_id: int | None, class_id: int | None = None) -> list[ExamResult]:
    if e.status == "open":
        raise HTTPException(409, "Compile the result first")
    stmt = select(ExamResult).where(ExamResult.exam_id == e.id)
    allowed = ctx.allowed_section_ids()
    if section_id:
        ctx.ensure_section_access(section_id)
        stmt = stmt.where(ExamResult.section_id == section_id)
    elif allowed is not None:
        stmt = stmt.where(ExamResult.section_id.in_(allowed or {-1}))
    if class_id:
        stmt = stmt.where(ExamResult.class_id == class_id)
    rows = list(ctx.db.scalars(stmt))
    order = {c.id: c.display_order for c in ctx.db.scalars(select(SchoolClass))}
    labels = {s.id: s.name for s in ctx.db.scalars(select(Section).where(Section.id.in_({r.section_id for r in rows})))} if rows else {}
    rows.sort(key=lambda r: (order.get(r.class_id, 0), labels.get(r.section_id, ""), r.roll_no or 0, r.id))
    return rows


@router.get("/{exam_id}/results")
def results(exam_id: int, section_id: int | None = None, class_id: int | None = None,
            ctx: Ctx = Depends(require("exams.view"))):
    e = _exam(ctx, exam_id)
    rows = _results(ctx, e, section_id, class_id)
    students = {s.id: s for s in ctx.db.scalars(select(Student).where(Student.id.in_([r.student_id for r in rows])))} if rows else {}
    subjects = dict(ctx.db.execute(select(Subject.id, Subject.name)).all())
    sections = {s.id: s.label for s in ctx.db.scalars(select(Section).where(Section.id.in_({r.section_id for r in rows})))} if rows else {}
    return [{"id": r.id, "student_id": r.student_id, "full_name": students[r.student_id].full_name,
             "admission_no": students[r.student_id].admission_no, "father_name": students[r.student_id].father_name,
             "section_id": r.section_id, "section": sections.get(r.section_id), "class_id": r.class_id,
             "roll_no": r.roll_no, "total_max": _s(r.total_max), "total_obtained": _s(r.total_obtained),
             "percentage": _s(r.percentage), "grade": r.grade, "gpa": _s(r.gpa), "result": r.result,
             "failed_subjects": r.failed_subjects, "section_position": r.section_position,
             "class_position": r.class_position,
             "attendance": (f"{Decimal(r.attendance_attended).normalize():f}/{r.attendance_working}"
                            if r.attendance_working else None),
             "teacher_remarks": r.teacher_remarks, "principal_remarks": r.principal_remarks,
             "subjects": [{"subject_id": s.subject_id, "subject": subjects.get(s.subject_id), "max": _s(s.max_marks),
                           "obtained": _s(s.obtained), "grace": _s(s.grace), "percentage": _s(s.percentage),
                           "grade": s.grade, "passed": s.passed, "is_absent": s.is_absent,
                           "position": s.subject_position} for s in r.subjects]}
            for r in rows]


class RemarksIn(BaseModel):
    teacher_remarks: str | None = Field(default=None, max_length=300)
    principal_remarks: str | None = Field(default=None, max_length=300)


@router.put("/{exam_id}/results/{result_id}/remarks")
def put_remarks(exam_id: int, result_id: int, body: RemarksIn, ctx: Ctx = Depends(require("marks.edit"))):
    e = _exam(ctx, exam_id)
    r = ctx.db.get(ExamResult, result_id)
    if r is None or r.exam_id != e.id:
        raise HTTPException(404, "Result not found")
    ctx.ensure_section_access(r.section_id)
    if e.status == "published":
        raise HTTPException(409, "The result is published; reopen it to change remarks")
    data = {"teacher_remarks": (body.teacher_remarks or "").strip() or None}
    if ctx.has("exams.approve"):
        data["principal_remarks"] = (body.principal_remarks or "").strip() or None
    elif (body.principal_remarks or None) != r.principal_remarks:
        raise HTTPException(403, "Only the principal or examination approver can write the principal's remarks")
    diff = apply_changes(r, data)
    if diff:
        audit_ctx(ctx, "update", "exam_result", r.id, "Result card remarks", diff)
    ctx.db.commit()
    return {"teacher_remarks": r.teacher_remarks, "principal_remarks": r.principal_remarks}


@router.get("/{exam_id}/results/export")
def export_results(exam_id: int, section_id: int | None = None, ctx: Ctx = Depends(require("exams.export"))):
    from app.services.export import add_sheet, workbook, xlsx_response
    e = _exam(ctx, exam_id)
    data = results(exam_id, section_id, None, ctx)
    subj_names = []
    for r in data:
        for s in r["subjects"]:
            if s["subject"] not in subj_names:
                subj_names.append(s["subject"])
    wb = workbook()
    head = ["Section", "Roll", "Adm. No", "Student", "Father"] + subj_names + \
           ["Total", "Max", "%", "Grade", "GPA", "Result", "Sec. pos", "Class pos", "Attendance"]
    rows = []
    for r in data:
        by = {s["subject"]: ("ABS" if s["is_absent"] else float(s["obtained"])) for s in r["subjects"]}
        rows.append([r["section"], r["roll_no"], r["admission_no"], r["full_name"], r["father_name"]]
                    + [by.get(n, "") for n in subj_names]
                    + [float(r["total_obtained"]), float(r["total_max"]), float(r["percentage"]), r["grade"],
                       float(r["gpa"]) if r["gpa"] else "", r["result"].upper(), r["section_position"] or "",
                       r["class_position"] or "", r["attendance"] or ""])
    add_sheet(wb, "Results", head, rows)
    audit_ctx(ctx, "export", "exam", e.id, f"Exported results of {e.name}")
    ctx.db.commit()
    return xlsx_response(wb, f"results-{e.id}.xlsx")


@router.get("/{exam_id}/analysis")
def exam_analysis(exam_id: int, class_id: int | None = None, ctx: Ctx = Depends(require("exams.view"))):
    e = _exam(ctx, exam_id)
    if ctx.is_teacher_only:
        raise HTTPException(403, "Ask the examination controller for the school-wide analysis")
    return svc.analysis(ctx.db, e, class_id)


@router.get("/students/{student_id}/history")
def history(student_id: int, ctx: Ctx = Depends(require("exams.view"))):
    st = ctx.get_student(student_id, include_deleted=True)
    return svc.student_history(ctx.db, st.id, published_only=False)


# ---------------------------------------------------------------- printing
@router.get("/{exam_id}/report-cards")
def report_cards(exam_id: int, request: Request, section_id: int | None = None, student_id: int | None = None,
                 orientation: str | None = Query(default=None, pattern="^(portrait|landscape)$"),
                 ctx: Ctx = Depends(require("exams.print"))):
    from app.services.document_pdf import result_cards_pdf
    e = _exam(ctx, exam_id)
    rows = _results(ctx, e, section_id)
    if student_id:
        rows = [r for r in rows if r.student_id == student_id]
        if not rows:
            raise HTTPException(404, "No result for this student in the exam")
    settings = report_card_settings(ctx)
    if orientation:
        settings["orientation"] = orientation
    audit_ctx(ctx, "print", "exam", e.id, f"Printed {len(rows)} result card(s) of {e.name}")
    ctx.db.commit()
    return _pdf(result_cards_pdf(ctx.db, e, rows, settings, base_url(ctx, request)), f"result-cards-{e.id}.pdf")


@router.get("/{exam_id}/date-sheet")
def date_sheet(exam_id: int, class_id: int | None = None, ctx: Ctx = Depends(require("exams.view"))):
    from app.services.document_pdf import date_sheet_pdf
    e = _exam(ctx, exam_id)
    if not e.papers:
        raise HTTPException(409, "The exam has no papers yet")
    return _pdf(date_sheet_pdf(ctx.db, e, [class_id] if class_id else None), f"date-sheet-{e.id}.pdf")


@router.get("/{exam_id}/roll-slips")
def roll_slips(exam_id: int, section_id: int, ctx: Ctx = Depends(require("exams.print"))):
    from app.services.document_pdf import roll_slips_pdf
    e = _exam(ctx, exam_id)
    sec = _section_in_exam(ctx, e, section_id)
    rows = [(enr, st, sec) for enr, st in svc.roster(ctx.db, sec.id, e.session_id)]
    return _pdf(roll_slips_pdf(ctx.db, e, rows), f"roll-slips-{e.id}-{sec.id}.pdf")


# ---------------------------------------------------------------- annual (combined) results
class AnnualExam(BaseModel):
    exam_id: int
    weight: Decimal = Field(gt=0, le=100)


class AnnualIn(BaseModel):
    class_id: int
    exams: list[AnnualExam] = Field(min_length=1, max_length=8)
    section_id: int | None = None


def _annual(ctx: Ctx, body: AnnualIn) -> dict:
    if len({x.exam_id for x in body.exams}) != len(body.exams):
        raise HTTPException(422, "An exam is listed twice")
    data = svc.annual(ctx.db, ctx.campus_id, [(x.exam_id, x.weight) for x in body.exams], body.class_id)
    allowed = ctx.allowed_section_ids()
    if body.section_id:
        ctx.ensure_section_access(body.section_id)
        data["students"] = [s for s in data["students"] if s["section_id"] == body.section_id]
    elif allowed is not None:
        data["students"] = [s for s in data["students"] if s["section_id"] in allowed]
    return data


@router.post("/annual")
def annual(body: AnnualIn, ctx: Ctx = Depends(require("exams.view"))):
    return _annual(ctx, body)


@router.post("/annual/report-cards")
def annual_cards(body: AnnualIn, ctx: Ctx = Depends(require("exams.print"))):
    from app.services.document_pdf import annual_cards_pdf
    data = _annual(ctx, body)
    audit_ctx(ctx, "print", "annual_result", body.class_id, f"Printed {len(data['students'])} annual result card(s)")
    ctx.db.commit()
    return _pdf(annual_cards_pdf(ctx.db, ctx.campus_id, data, data["students"], report_card_settings(ctx)),
                "annual-result-cards.pdf")

