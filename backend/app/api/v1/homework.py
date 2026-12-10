"""Homework & school diary: daily homework, classwork, weekly/monthly plans, holiday homework
(English or Urdu), attachments, submission tracking with feedback, parent notification and the
printable diary."""
from __future__ import annotations

import re
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from app.api.deps import Ctx, require
from app.core.config import get_settings
from app.models import Employee, Section, Subject
from app.models.homework import KIND_LABELS, Homework, HomeworkAttachment, HomeworkSubmission
from app.services import academic_pdf
from app.services import homework as svc
from app.services import staff as staff_svc
from app.services.common import apply_changes, audit_ctx, paginate
from app.services.exams import teacher_employee
from app.services.files import detect_mime, save_upload
from app.services.pdf import _profile

router = APIRouter(prefix="/homework", tags=["homework"])
MAX_ATTACHMENTS = 5


class HomeworkIn(BaseModel):
    section_id: int
    subject_id: int | None = None
    kind: str = "homework"
    title: str = Field(min_length=2, max_length=200)
    details: str = Field(min_length=1, max_length=5000)
    language: str = Field(default="en", pattern=r"^(en|ur)$")
    assigned_on: date
    due_date: date | None = None
    requires_submission: bool = False
    employee_id: int | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.kind not in KIND_LABELS:
            raise ValueError("Unknown type")
        if self.due_date and self.due_date < self.assigned_on:
            raise ValueError("The due date cannot be before the date given")
        if self.kind in ("weekly_plan", "monthly_plan", "holiday") and not self.due_date:
            raise ValueError("Plans and holiday homework need an end date")
        if self.kind in ("weekly_plan", "monthly_plan", "classwork"):
            self.requires_submission = False
        return self


def _out(ctx: Ctx, h: Homework, counts: dict | None = None) -> dict:
    s = ctx.db.get(Section, h.section_id)
    sub = ctx.db.get(Subject, h.subject_id) if h.subject_id else None
    t = ctx.db.get(Employee, h.employee_id) if h.employee_id else None
    return {"id": h.id, "section_id": h.section_id, "section": s.label, "subject_id": h.subject_id,
            "subject": sub.name if sub else None, "kind": h.kind, "kind_label": KIND_LABELS[h.kind],
            "title": h.title, "details": h.details, "language": h.language, "assigned_on": h.assigned_on,
            "due_date": h.due_date, "requires_submission": h.requires_submission, "employee_id": h.employee_id,
            "teacher": t.full_name if t else None, "notified_at": h.notified_at,
            "attachments": [{"id": a.id, "original_name": a.original_name, "mime_type": a.mime_type,
                             "size_bytes": a.size_bytes} for a in h.attachments],
            "checked": (counts or {}).get(h.id, 0),
            "can_edit": ctx.has("homework.edit") and svc.can_post(ctx, s, h.subject_id, h.session_id)}


def _validate(ctx: Ctx, body: HomeworkIn, session_id: int) -> tuple[Section, int | None]:
    sec = ctx.ensure_section_access(body.section_id)
    if body.subject_id:
        sub = ctx.db.get(Subject, body.subject_id)
        if sub is None or sub.campus_id != ctx.campus_id:
            raise HTTPException(404, "Subject not found")
    if not svc.can_post(ctx, sec, body.subject_id, session_id):
        raise HTTPException(403, "You do not teach this subject in this class" if body.subject_id
                            else "Only the class teacher can post general diary notes")
    emp_id = body.employee_id
    if ctx.is_teacher_only:
        me = teacher_employee(ctx)
        emp_id = me.id if me else None
    elif emp_id:
        e = ctx.db.get(Employee, emp_id)
        if e is None or e.campus_id != ctx.campus_id:
            raise HTTPException(404, "Teacher not found")
    elif teacher_employee(ctx):
        emp_id = teacher_employee(ctx).id
    return sec, emp_id


# ---------------------------------------------------------------- list & edit
@router.get("")
def list_homework(section_id: int | None = None, subject_id: int | None = None, kind: str | None = None,
                  date_from: date | None = None, date_to: date | None = None, mine: bool = False,
                  page: int = 1, page_size: int = 50, ctx: Ctx = Depends(require("homework.view"))):
    sess = ctx.current_session()
    stmt = select(Homework).where(Homework.campus_id == ctx.campus_id, Homework.session_id == sess.id)
    allowed = ctx.allowed_section_ids()
    if section_id:
        ctx.ensure_section_access(section_id)
        stmt = stmt.where(Homework.section_id == section_id)
    elif allowed is not None:
        stmt = stmt.where(Homework.section_id.in_(allowed or {0}))
    if subject_id:
        stmt = stmt.where(Homework.subject_id == subject_id)
    if kind:
        stmt = stmt.where(Homework.kind == kind)
    if date_from:
        stmt = stmt.where(func.coalesce(Homework.due_date, Homework.assigned_on) >= date_from)
    if date_to:
        stmt = stmt.where(Homework.assigned_on <= date_to)
    if mine:
        me = teacher_employee(ctx)
        stmt = stmt.where(Homework.employee_id == (me.id if me else 0))
    rows, total = paginate(ctx.db, stmt.order_by(Homework.assigned_on.desc(), Homework.id.desc()), page, page_size)
    counts = dict(ctx.db.execute(select(HomeworkSubmission.homework_id, func.count())
                                 .where(HomeworkSubmission.homework_id.in_([h.id for h in rows] or [0]))
                                 .group_by(HomeworkSubmission.homework_id)).all())
    return {"items": [_out(ctx, h, counts) for h in rows], "total": total, "kinds": KIND_LABELS}


@router.post("", status_code=201)
def create(body: HomeworkIn, ctx: Ctx = Depends(require("homework.create"))):
    sess = ctx.current_session()
    if not sess.start_date <= body.assigned_on <= sess.end_date:
        raise HTTPException(422, "The date is outside the current academic session")
    sec, emp_id = _validate(ctx, body, sess.id)
    data = body.model_dump()
    data.update(employee_id=emp_id, title=body.title.strip(), details=body.details.strip())
    h = Homework(campus_id=ctx.campus_id, session_id=sess.id, created_by_id=ctx.user.id, **data)
    ctx.db.add(h)
    ctx.db.flush()
    audit_ctx(ctx, "create", "homework", h.id, f"{KIND_LABELS[h.kind]} for {sec.label}: {h.title}")
    ctx.db.commit()
    return _out(ctx, h)


@router.get("/{hw_id}")
def get_one(hw_id: int, ctx: Ctx = Depends(require("homework.view"))):
    return _out(ctx, svc.get_for(ctx, hw_id))


@router.put("/{hw_id}")
def update(hw_id: int, body: HomeworkIn, ctx: Ctx = Depends(require("homework.edit"))):
    h = svc.get_for(ctx, hw_id, write=True)
    if body.section_id != h.section_id:
        raise HTTPException(422, "The class cannot be changed; post it again for the other class")
    _, emp_id = _validate(ctx, body, h.session_id)
    data = body.model_dump(exclude={"section_id"})
    data.update(employee_id=emp_id if ctx.is_teacher_only or body.employee_id else h.employee_id,
                title=body.title.strip(), details=body.details.strip())
    if not data["requires_submission"] and h.requires_submission and ctx.db.scalar(
            select(HomeworkSubmission.id).where(HomeworkSubmission.homework_id == h.id).limit(1)):
        raise HTTPException(409, "Submissions are already recorded; keep submission tracking on")
    diff = apply_changes(h, data)
    audit_ctx(ctx, "update", "homework", h.id, f"Updated {h.title}", diff)
    ctx.db.commit()
    return _out(ctx, h)


@router.delete("/{hw_id}", status_code=204)
def delete(hw_id: int, ctx: Ctx = Depends(require("homework.view"))):
    h = svc.get_for(ctx, hw_id)
    own = h.created_by_id == ctx.user.id and ctx.has("homework.edit")
    if not (ctx.has("homework.delete") or own):
        raise HTTPException(403, "You can delete only what you posted")
    for a in h.attachments:
        p = get_settings().upload_dir / a.file_path
        if p.is_file():
            p.unlink()
    ctx.db.delete(h)
    audit_ctx(ctx, "delete", "homework", hw_id, f"Deleted {KIND_LABELS[h.kind]}: {h.title}")
    ctx.db.commit()


# ---------------------------------------------------------------- attachments
@router.post("/{hw_id}/attachments", status_code=201)
def add_attachment(hw_id: int, file: UploadFile = File(...), ctx: Ctx = Depends(require("homework.edit"))):
    h = svc.get_for(ctx, hw_id, write=True)
    if len(h.attachments) >= MAX_ATTACHMENTS:
        raise HTTPException(422, f"At most {MAX_ATTACHMENTS} attachments")
    rel = save_upload(file, f"homework/{ctx.campus_id}")
    path = get_settings().upload_dir / rel
    name = re.sub(r"[^\w.\- ]", "_", file.filename or "attachment")[:200]
    a = HomeworkAttachment(homework_id=h.id, file_path=rel, original_name=name, mime_type=detect_mime(path),
                           size_bytes=path.stat().st_size)
    h.attachments.append(a)
    ctx.db.flush()
    audit_ctx(ctx, "upload", "homework", h.id, f"Attached {name}")
    ctx.db.commit()
    return {"id": a.id}


def _attachment(ctx: Ctx, hw_id: int, att_id: int, write: bool = False) -> tuple[Homework, HomeworkAttachment]:
    h = svc.get_for(ctx, hw_id, write=write)
    a = next((x for x in h.attachments if x.id == att_id), None)
    if a is None:
        raise HTTPException(404, "Attachment not found")
    return h, a


@router.get("/{hw_id}/attachments/{att_id}")
def get_attachment(hw_id: int, att_id: int, ctx: Ctx = Depends(require("homework.view"))):
    _, a = _attachment(ctx, hw_id, att_id)
    path = get_settings().upload_dir / a.file_path
    if not path.is_file():
        raise HTTPException(404, "File missing from storage")
    return FileResponse(path, media_type=a.mime_type, filename=a.original_name)


@router.delete("/{hw_id}/attachments/{att_id}", status_code=204)
def delete_attachment(hw_id: int, att_id: int, ctx: Ctx = Depends(require("homework.edit"))):
    h, a = _attachment(ctx, hw_id, att_id, write=True)
    p = get_settings().upload_dir / a.file_path
    h.attachments.remove(a)
    ctx.db.flush()
    if p.is_file():
        p.unlink()
    audit_ctx(ctx, "delete", "homework", h.id, f"Removed attachment {a.original_name}")
    ctx.db.commit()


# ---------------------------------------------------------------- submissions
@router.get("/{hw_id}/submissions")
def get_submissions(hw_id: int, ctx: Ctx = Depends(require("homework.view"))):
    h = svc.get_for(ctx, hw_id)
    return {"homework": _out(ctx, h), "rows": svc.submissions(ctx.db, h)}


class SubRow(BaseModel):
    student_id: int
    status: str | None = None
    feedback: str | None = Field(default=None, max_length=500)


@router.put("/{hw_id}/submissions")
def save_submissions(hw_id: int, body: list[SubRow], ctx: Ctx = Depends(require("homework.edit"))):
    h = svc.get_for(ctx, hw_id, write=True)
    n = svc.save_submissions(ctx.db, h, [r.model_dump() for r in body], ctx.user.id, date.today())
    audit_ctx(ctx, "update", "homework_submission", h.id, f"Checked {h.title}: {n} change(s)")
    ctx.db.commit()
    return {"changed": n, "rows": svc.submissions(ctx.db, h)}


# ---------------------------------------------------------------- diary
@router.get("/diary/day")
def diary_day(section_id: int, on: date, ctx: Ctx = Depends(require("homework.view"))):
    sec = ctx.ensure_section_access(section_id)
    items = svc.diary_items(ctx.db, ctx.campus_id, sec.id, on)
    return {"section": sec.label, "date": on, "items": [_out(ctx, h) for h in items]}


class DiarySendIn(BaseModel):
    section_id: int
    on: date


@router.post("/diary/send")
def send_diary(body: DiarySendIn, ctx: Ctx = Depends(require("homework.edit"))):
    sess = ctx.current_session()
    sec = ctx.ensure_section_access(body.section_id)
    if ctx.is_teacher_only:
        me = teacher_employee(ctx)
        if me is None or sec.class_teacher_id != me.id:
            raise HTTPException(403, "Only the class teacher sends the day's diary to parents")
    prof, _ = _profile(ctx.db, ctx.campus_id)
    n = svc.send_diary(ctx.db, ctx.campus_id, sec, sess.id, body.on, ctx.user.id,
                       prof.school_name if prof else "")
    audit_ctx(ctx, "notify", "homework", None, f"Queued {n} diary message(s) for {sec.label}, {body.on:%d-%m-%Y}")
    ctx.db.commit()
    return {"queued": n}


@router.get("/diary/pdf")
def diary_pdf(section_id: int, date_from: date, date_to: date | None = None,
              include_empty: bool = Query(default=False),
              ctx: Ctx = Depends(require("homework.print"))):
    sec = ctx.ensure_section_access(section_id)
    date_to = date_to or date_from
    if date_to < date_from or (date_to - date_from).days > 31:
        raise HTTPException(422, "Choose up to 31 days")
    days = staff_svc.school_days(ctx.db, ctx.campus_id, date_from, date_to) if date_to > date_from else [date_from]
    pages = []
    for d in days:
        items = svc.diary_items(ctx.db, ctx.campus_id, sec.id, d)
        if items or include_empty or len(days) == 1:
            pages.append((d, items))
    data = academic_pdf.diary_pdf(ctx.db, ctx.campus_id, sec, pages)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="diary-{sec.label}-{date_from}.pdf"'})


@router.get("/stats/teachers")
def teacher_stats(date_from: date, date_to: date, ctx: Ctx = Depends(require("homework.view", "employees.view"))):
    """How much each teacher posted and checked in a period (used for homework checking)."""
    if date_to < date_from:
        raise HTTPException(422, "The end date is before the start date")
    rows = ctx.db.execute(select(Homework.employee_id, func.count(Homework.id)).where(
        Homework.campus_id == ctx.campus_id, Homework.assigned_on.between(date_from, date_to),
        Homework.employee_id.is_not(None)).group_by(Homework.employee_id)).all()
    checked = dict(ctx.db.execute(select(Homework.employee_id, func.count(func.distinct(Homework.id)))
                                  .join(HomeworkSubmission, HomeworkSubmission.homework_id == Homework.id)
                                  .where(Homework.campus_id == ctx.campus_id,
                                         Homework.assigned_on.between(date_from, date_to))
                                  .group_by(Homework.employee_id)).all())
    out = []
    for eid, n in rows:
        e = ctx.db.get(Employee, eid)
        out.append({"employee_id": eid, "name": e.full_name, "posted": n, "checked": checked.get(eid, 0)})
    return sorted(out, key=lambda r: r["name"])

