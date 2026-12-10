"""Inspection & performance monitoring: checklists (daily / weekly / monthly), inspection
records with scores, student observations (notebooks, homework, uniform, discipline,
cleanliness, progress), the teacher performance report and printable monitoring sheets."""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import Ctx, require, require_any
from app.models import Employee, Section, Subject, User
from app.models.inspection import (
    CATEGORY_LABELS,
    FREQUENCIES,
    ITEM_KINDS,
    OBSERVATION_CATEGORIES,
    OBSERVATION_RATINGS,
    Inspection,
    InspectionItem,
    InspectionScore,
    InspectionTemplate,
)
from app.services import academic_pdf
from app.services import inspection as svc
from app.services import staff as staff_svc
from app.services.common import audit_ctx, paginate
from app.services.exams import roster

router = APIRouter(prefix="/inspection", tags=["inspection"])


def _pdf(data: bytes, name: str) -> Response:
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


# ---------------------------------------------------------------- templates
class ItemIn(BaseModel):
    id: int | None = None
    label: str = Field(min_length=2, max_length=150)
    category: str = Field(default="general", min_length=2, max_length=30)
    kind: str = "rating"
    max_score: int = Field(default=5, ge=1, le=100)
    is_active: bool = True

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in ITEM_KINDS:
            raise ValueError("kind must be rating, yes_no or percent")
        return v


class TemplateIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    frequency: str = "daily"
    is_active: bool = True
    items: list[ItemIn] = Field(min_length=1, max_length=40)

    @field_validator("frequency")
    @classmethod
    def _freq(cls, v: str) -> str:
        if v not in FREQUENCIES:
            raise ValueError("frequency must be daily, weekly or monthly")
        return v


def _tpl_out(t: InspectionTemplate) -> dict:
    return {"id": t.id, "name": t.name, "frequency": t.frequency, "is_active": t.is_active,
            "items": [{"id": i.id, "seq": i.seq, "label": i.label, "category": i.category, "kind": i.kind,
                       "max_score": 1 if i.kind == "yes_no" else i.max_score, "is_active": i.is_active}
                      for i in sorted(t.items, key=lambda i: i.seq)]}


def _tpl(ctx: Ctx, template_id: int) -> InspectionTemplate:
    t = ctx.db.get(InspectionTemplate, template_id)
    if t is None or t.campus_id != ctx.campus_id:
        raise HTTPException(404, "Checklist not found")
    return t


@router.get("/templates")
def list_templates(ctx: Ctx = Depends(require("inspection.view"))):
    return [_tpl_out(t) for t in ctx.db.scalars(select(InspectionTemplate).where(
        InspectionTemplate.campus_id == ctx.campus_id).order_by(InspectionTemplate.id))]


def _apply_items(ctx: Ctx, t: InspectionTemplate, items: list[ItemIn]) -> None:
    current = {i.id: i for i in t.items}
    given = {i.id for i in items if i.id}
    if given - set(current):
        raise HTTPException(404, "An item in the list does not belong to this checklist")
    for iid, it in current.items():
        if iid not in given:
            used = ctx.db.scalar(select(InspectionScore.id).where(InspectionScore.item_id == iid).limit(1))
            if used:
                it.is_active = False  # keep history readable
            else:
                t.items.remove(it)
    ctx.db.flush()
    for it in t.items:  # free seq numbers (unique per checklist)
        it.seq = 1000 + it.id
    ctx.db.flush()
    n = 0
    for body in items:
        n += 1
        it = current.get(body.id) if body.id else None
        mx = 1 if body.kind == "yes_no" else (100 if body.kind == "percent" else body.max_score)
        if it is None:
            t.items.append(InspectionItem(seq=n, label=body.label.strip(), category=body.category.strip().lower(),
                                          kind=body.kind, max_score=mx, is_active=body.is_active))
        else:
            if (it.kind != body.kind or it.max_score != mx) and ctx.db.scalar(
                    select(InspectionScore.id).where(InspectionScore.item_id == it.id).limit(1)):
                raise HTTPException(409, f"“{it.label}” already has scores; its scale cannot change. "
                                         "Remove it and add a new item instead.")
            it.seq, it.label, it.category, it.kind, it.max_score, it.is_active = (
                n, body.label.strip(), body.category.strip().lower(), body.kind, mx, body.is_active)
    for it in t.items:  # retired items go after the live ones
        if it.seq >= 1000:
            n += 1
            it.seq = n
    ctx.db.flush()


@router.post("/templates", status_code=201)
def create_template(body: TemplateIn, ctx: Ctx = Depends(require("inspection.create"))):
    t = InspectionTemplate(campus_id=ctx.campus_id, name=body.name.strip(), frequency=body.frequency,
                           is_active=body.is_active)
    ctx.db.add(t)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, f"A checklist named {body.name} already exists") from None
    _apply_items(ctx, t, body.items)
    audit_ctx(ctx, "create", "inspection_template", t.id, f"Added checklist {t.name}")
    ctx.db.commit()
    return _tpl_out(t)


@router.put("/templates/{template_id}")
def update_template(template_id: int, body: TemplateIn, ctx: Ctx = Depends(require("inspection.edit"))):
    t = _tpl(ctx, template_id)
    t.name, t.frequency, t.is_active = body.name.strip(), body.frequency, body.is_active
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, f"A checklist named {body.name} already exists") from None
    _apply_items(ctx, t, body.items)
    audit_ctx(ctx, "update", "inspection_template", t.id, f"Updated checklist {t.name}")
    ctx.db.commit()
    return _tpl_out(t)


# ---------------------------------------------------------------- inspections
class InspectionIn(BaseModel):
    template_id: int
    inspection_date: date
    section_id: int | None = None
    employee_id: int | None = None
    subject_id: int | None = None
    remarks: str | None = Field(default=None, max_length=3000)
    scores: dict[int, dict] = Field(default_factory=dict)


def _subject_line(ctx: Ctx, i: Inspection) -> str:
    parts = []
    if i.employee_id:
        parts.append(f"Teacher: {ctx.db.get(Employee, i.employee_id).full_name}")
    if i.section_id:
        parts.append(f"Class: {ctx.db.get(Section, i.section_id).label}")
    if i.subject_id:
        parts.append(f"Subject: {ctx.db.get(Subject, i.subject_id).name}")
    return " · ".join(parts)


def _insp_out(ctx: Ctx, i: Inspection, full: bool = False) -> dict:
    t = ctx.db.get(InspectionTemplate, i.template_id)
    u = ctx.db.get(User, i.inspector_id) if i.inspector_id else None
    d = {"id": i.id, "template_id": t.id, "template": t.name, "frequency": t.frequency,
         "inspection_date": i.inspection_date, "section_id": i.section_id,
         "section": ctx.db.get(Section, i.section_id).label if i.section_id else None,
         "employee_id": i.employee_id,
         "teacher": ctx.db.get(Employee, i.employee_id).full_name if i.employee_id else None,
         "subject_id": i.subject_id,
         "subject": ctx.db.get(Subject, i.subject_id).name if i.subject_id else None,
         "inspector": u.full_name if u else None, "percent": i.percent, "remarks": i.remarks}
    if full:
        d["scores"] = {s.item_id: {"score": s.score, "remark": s.remark} for s in i.scores}
    return d


def _check_refs(ctx: Ctx, body: InspectionIn) -> InspectionTemplate:
    t = _tpl(ctx, body.template_id)
    if not (body.section_id or body.employee_id):
        raise HTTPException(422, "Choose the class or the teacher inspected")
    if body.inspection_date > date.today():
        raise HTTPException(422, "The inspection date cannot be in the future")
    if body.section_id:
        s = ctx.db.get(Section, body.section_id)
        if s is None or s.campus_id != ctx.campus_id:
            raise HTTPException(404, "Section not found")
    if body.employee_id:
        e = ctx.db.get(Employee, body.employee_id)
        if e is None or e.campus_id != ctx.campus_id:
            raise HTTPException(404, "Teacher not found")
        if e.user_id == ctx.user.id:
            raise HTTPException(403, "You cannot inspect yourself")
    if body.subject_id:
        sub = ctx.db.get(Subject, body.subject_id)
        if sub is None or sub.campus_id != ctx.campus_id:
            raise HTTPException(404, "Subject not found")
    return t


@router.get("/records")
def list_records(template_id: int | None = None, employee_id: int | None = None, section_id: int | None = None,
                 date_from: date | None = None, date_to: date | None = None, page: int = 1, page_size: int = 50,
                 ctx: Ctx = Depends(require("inspection.view"))):
    stmt = select(Inspection).where(Inspection.campus_id == ctx.campus_id)
    if template_id:
        stmt = stmt.where(Inspection.template_id == template_id)
    if employee_id:
        stmt = stmt.where(Inspection.employee_id == employee_id)
    if section_id:
        stmt = stmt.where(Inspection.section_id == section_id)
    if date_from:
        stmt = stmt.where(Inspection.inspection_date >= date_from)
    if date_to:
        stmt = stmt.where(Inspection.inspection_date <= date_to)
    rows, total = paginate(ctx.db, stmt.order_by(Inspection.inspection_date.desc(), Inspection.id.desc()),
                           page, page_size)
    return {"items": [_insp_out(ctx, i) for i in rows], "total": total}


@router.post("/records", status_code=201)
def create_record(body: InspectionIn, ctx: Ctx = Depends(require("inspection.create"))):
    t = _check_refs(ctx, body)
    if not t.is_active:
        raise HTTPException(422, "This checklist is no longer in use")
    i = Inspection(campus_id=ctx.campus_id, template_id=t.id, inspection_date=body.inspection_date,
                   section_id=body.section_id, employee_id=body.employee_id, subject_id=body.subject_id,
                   inspector_id=ctx.user.id, remarks=(body.remarks or "").strip() or None)
    ctx.db.add(i)
    ctx.db.flush()
    svc.save_inspection(ctx.db, i, t, body.scores)
    audit_ctx(ctx, "create", "inspection", i.id, f"{t.name} {body.inspection_date:%d-%m-%Y}: {i.percent}% "
              f"({_subject_line(ctx, i)})")
    ctx.db.commit()
    return _insp_out(ctx, i, full=True)


def _record(ctx: Ctx, rec_id: int) -> Inspection:
    i = ctx.db.get(Inspection, rec_id)
    if i is None or i.campus_id != ctx.campus_id:
        raise HTTPException(404, "Inspection not found")
    return i


@router.get("/records/{rec_id}")
def get_record(rec_id: int, ctx: Ctx = Depends(require("inspection.view"))):
    i = _record(ctx, rec_id)
    return {**_insp_out(ctx, i, full=True), "checklist": _tpl_out(ctx.db.get(InspectionTemplate, i.template_id))}


@router.put("/records/{rec_id}")
def update_record(rec_id: int, body: InspectionIn, ctx: Ctx = Depends(require("inspection.edit"))):
    i = _record(ctx, rec_id)
    if body.template_id != i.template_id:
        raise HTTPException(422, "The checklist of a recorded inspection cannot change")
    if i.inspector_id != ctx.user.id and not ctx.has("inspection.delete"):
        raise HTTPException(403, "Only the inspector (or someone who may delete inspections) can change it")
    t = _check_refs(ctx, body)
    i.inspection_date, i.section_id, i.employee_id, i.subject_id = (body.inspection_date, body.section_id,
                                                                    body.employee_id, body.subject_id)
    i.remarks = (body.remarks or "").strip() or None
    svc.save_inspection(ctx.db, i, t, body.scores)
    audit_ctx(ctx, "update", "inspection", i.id, f"Updated {t.name} {i.inspection_date:%d-%m-%Y}: {i.percent}%")
    ctx.db.commit()
    return _insp_out(ctx, i, full=True)


@router.delete("/records/{rec_id}", status_code=204)
def delete_record(rec_id: int, ctx: Ctx = Depends(require("inspection.delete"))):
    i = _record(ctx, rec_id)
    ctx.db.delete(i)
    audit_ctx(ctx, "delete", "inspection", rec_id, f"Deleted inspection of {i.inspection_date:%d-%m-%Y}")
    ctx.db.commit()


@router.get("/records/{rec_id}/pdf")
def record_pdf(rec_id: int, ctx: Ctx = Depends(require("inspection.print"))):
    i = _record(ctx, rec_id)
    t = ctx.db.get(InspectionTemplate, i.template_id)
    u = ctx.db.get(User, i.inspector_id) if i.inspector_id else None
    return _pdf(academic_pdf.inspection_report_pdf(ctx.db, ctx.campus_id, i, t, _subject_line(ctx, i),
                                                   u.full_name if u else "—"), f"inspection-{i.id}.pdf")


# ---------------------------------------------------------------- student observations
OBS_VIEW = require_any("inspection.view", "homework.view")
OBS_EDIT = require_any("inspection.create", "homework.edit")


@router.get("/observations")
def observations(section_id: int, category: str, date_from: date, date_to: date | None = None,
                 ctx: Ctx = Depends(OBS_VIEW)):
    if category not in OBSERVATION_CATEGORIES:
        raise HTTPException(422, "Unknown category")
    sec = ctx.ensure_section_access(section_id)
    sess = ctx.current_session()
    date_to = date_to or date_from
    if date_to < date_from or (date_to - date_from).days > 62:
        raise HTTPException(422, "Choose up to two months")
    dates = staff_svc.school_days(ctx.db, ctx.campus_id, date_from, date_to) if date_to > date_from else [date_from]
    grid = svc.observation_grid(ctx.db, sec.id, category, dates)
    rows = []
    for enr, st in roster(ctx.db, sec.id, sess.id):
        marks = grid.get(st.id, {})
        rows.append({"student_id": st.id, "roll_no": enr.roll_no, "name": st.full_name,
                     "marks": {d.isoformat(): {"rating": o.rating, "remark": o.remark} for d, o in marks.items()}})
    return {"section": sec.label, "category": category, "category_label": CATEGORY_LABELS[category],
            "dates": dates, "ratings": list(OBSERVATION_RATINGS), "rows": rows}


class ObsRow(BaseModel):
    student_id: int
    rating: str | None = None
    remark: str | None = Field(default=None, max_length=200)


class ObsIn(BaseModel):
    section_id: int
    obs_date: date
    category: str
    rows: list[ObsRow]


@router.put("/observations")
def save_observations(body: ObsIn, ctx: Ctx = Depends(OBS_EDIT)):
    sec = ctx.ensure_section_access(body.section_id)
    sess = ctx.current_session()
    if body.obs_date > date.today():
        raise HTTPException(422, "The date cannot be in the future")
    if not sess.start_date <= body.obs_date <= sess.end_date:
        raise HTTPException(422, "The date is outside the current academic session")
    n = svc.save_observations(ctx.db, ctx.campus_id, sess.id, sec, body.obs_date, body.category,
                              [r.model_dump() for r in body.rows], ctx.user.id)
    audit_ctx(ctx, "update", "student_observation", sec.id,
              f"{CATEGORY_LABELS.get(body.category, body.category)} check, {sec.label}, "
              f"{body.obs_date:%d-%m-%Y}: {n} change(s)")
    ctx.db.commit()
    return {"changed": n}


@router.get("/students/{student_id}/progress")
def student_progress(student_id: int, date_from: date, date_to: date, ctx: Ctx = Depends(OBS_VIEW)):
    st = ctx.get_student(student_id)
    return {"student": st.full_name, "categories": CATEGORY_LABELS,
            "counts": svc.student_progress(ctx.db, st.id, date_from, date_to)}


# ---------------------------------------------------------------- performance
@router.get("/performance")
def performance(date_from: date, date_to: date, employee_id: int | None = None,
                ctx: Ctx = Depends(require("inspection.view", "employees.view"))):
    if date_to < date_from:
        raise HTTPException(422, "The end date is before the start date")
    return svc.teacher_performance(ctx.db, ctx.campus_id, date_from, date_to, employee_id)


@router.get("/performance/pdf")
def performance_pdf(date_from: date, date_to: date,
                    ctx: Ctx = Depends(require("inspection.print", "employees.view"))):
    if date_to < date_from:
        raise HTTPException(422, "The end date is before the start date")
    rows = svc.teacher_performance(ctx.db, ctx.campus_id, date_from, date_to)
    return _pdf(academic_pdf.performance_pdf(ctx.db, ctx.campus_id, rows, date_from, date_to),
                f"teacher-performance-{date_from}.pdf")


# ---------------------------------------------------------------- printable sheets
def sheet_dates(ctx: Ctx, mode: str, start: date, columns: int, frequency: str = "daily") -> list[date]:
    """Date columns: a school week, a month, or a chosen number of columns from a start date.
    Weekly checklists get one column per week, monthly ones one per month."""
    if frequency == "monthly":
        out, d = [], start.replace(day=1)
        for _ in range(columns if mode == "custom" else 1):
            out.append(d)
            d = (d + timedelta(days=32)).replace(day=1)
        return out
    if frequency == "weekly":
        if mode == "month":
            # one column per week that has a working day in the month, labelled with that first day
            first = start.replace(day=1)
            last = start.replace(day=calendar.monthrange(start.year, start.month)[1])
            wd = set(staff_svc.working_days(ctx.db, ctx.campus_id))
            d = first - timedelta(days=first.weekday())
            out = []
            while d <= last:
                days = [d + timedelta(days=i) for i in range(7)]
                work = [x for x in days if first <= x <= last and x.weekday() in wd]
                if work:
                    out.append(work[0])
                d += timedelta(days=7)
            return out
        d = start - timedelta(days=start.weekday())
        return [d + timedelta(days=7 * i) for i in range(columns if mode == "custom" else 1)]
    if mode == "week":
        monday = start - timedelta(days=start.weekday())
        return staff_svc.school_days(ctx.db, ctx.campus_id, monday, monday + timedelta(days=6))
    if mode == "month":
        last = start.replace(day=calendar.monthrange(start.year, start.month)[1])
        return staff_svc.school_days(ctx.db, ctx.campus_id, start.replace(day=1), last)
    out, d = [], start
    wd = set(staff_svc.working_days(ctx.db, ctx.campus_id))
    while len(out) < columns and (d - start).days < 400:
        if d.weekday() in wd:
            out.append(d)
        d += timedelta(days=1)
    return out


@router.get("/sheets/students")
def student_sheet(section_id: int, category: str, start: date,
                  mode: str = Query(default="week", pattern=r"^(week|month|custom)$"),
                  columns: int = Query(default=6, ge=1, le=31), filled: bool = False,
                  min_rows: int = Query(default=20, ge=20, le=80),
                  ctx: Ctx = Depends(require_any("inspection.print", "homework.print"))):
    """Weekly or monthly student monitoring sheet: at least 20 rows, chosen date columns,
    remarks and signature areas. Blank for hand filling, or filled from recorded checks."""
    if category not in OBSERVATION_CATEGORIES:
        raise HTTPException(422, "Unknown category")
    sec = ctx.ensure_section_access(section_id)
    sess = ctx.current_session()
    dates = sheet_dates(ctx, mode, start, columns)
    if not dates:
        raise HTTPException(422, "No working days in this period")
    if len(dates) > 31:
        dates = dates[:31]
    students = roster(ctx.db, sec.id, sess.id)
    fill = None
    if filled:
        grid = svc.observation_grid(ctx.db, sec.id, category, dates)
        fill = {n: {d: o.rating for d, o in grid.get(st.id, {}).items()} for n, (_, st) in enumerate(students)}
    title = {"week": "Weekly Monitoring Sheet", "month": "Monthly Monitoring Sheet"}.get(mode, "Monitoring Sheet")
    data = academic_pdf.monitoring_sheet_pdf(
        ctx.db, ctx.campus_id, sec, title, CATEGORY_LABELS[category],
        [(str(e.roll_no or ""), st.full_name) for e, st in students], dates, fill, min_rows=min_rows)
    return _pdf(data, f"monitoring-{category}-{sec.label}-{start}.pdf")


@router.get("/sheets/checklist")
def checklist_sheet(template_id: int, start: date, section_id: int | None = None, employee_id: int | None = None,
                    mode: str = Query(default="week", pattern=r"^(week|month|custom)$"),
                    columns: int = Query(default=6, ge=1, le=31),
                    ctx: Ctx = Depends(require("inspection.print"))):
    t = _tpl(ctx, template_id)
    parts = []
    if employee_id:
        e = ctx.db.get(Employee, employee_id)
        if e is None or e.campus_id != ctx.campus_id:
            raise HTTPException(404, "Teacher not found")
        parts.append(f"Teacher: {e.full_name}")
    if section_id:
        s = ctx.db.get(Section, section_id)
        if s is None or s.campus_id != ctx.campus_id:
            raise HTTPException(404, "Section not found")
        parts.append(f"Class: {s.label}")
    dates = sheet_dates(ctx, mode, start, columns, t.frequency)
    if not dates:
        raise HTTPException(422, "No working days in this period")
    data = academic_pdf.inspection_sheet_pdf(ctx.db, ctx.campus_id, t, " · ".join(parts) or "Teacher / class: ________",
                                             dates[:31])
    return _pdf(data, f"checklist-{t.id}-{start}.pdf")
