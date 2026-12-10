"""Inspection rules: default checklists, scoring, student observations and the teacher
performance report (inspections + punctuality + evaluations + homework)."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models import Employee, EmployeeAttendance, Section
from app.models.homework import Homework
from app.models.inspection import (
    DEFAULT_TEMPLATES,
    OBSERVATION_CATEGORIES,
    OBSERVATION_RATINGS,
    Inspection,
    InspectionItem,
    InspectionScore,
    InspectionTemplate,
    StudentObservation,
)
from app.models.staff import StaffEvaluation
from app.services.exams import roster


def ensure_defaults(db, campus_id: int) -> None:
    if db.scalar(select(InspectionTemplate.id).where(InspectionTemplate.campus_id == campus_id).limit(1)) is not None:
        return
    for name, freq, items in DEFAULT_TEMPLATES:
        t = InspectionTemplate(campus_id=campus_id, name=name, frequency=freq)
        for i, (label, cat, kind, mx) in enumerate(items, start=1):
            t.items.append(InspectionItem(seq=i, label=label, category=cat, kind=kind, max_score=mx))
        db.add(t)
    db.flush()


def _q(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), ROUND_HALF_UP)


def score(template: InspectionTemplate, values: dict[int, dict]) -> tuple[list[tuple[InspectionItem, Decimal | None, str | None]], Decimal | None]:
    """values: item_id -> {score, remark}. Missing or null score = not applicable (excluded)."""
    items = {i.id: i for i in template.items}
    unknown = set(values) - set(items)
    if unknown:
        raise HTTPException(422, "A score refers to an item that is not on this checklist")
    rows, got, out_of = [], Decimal(0), Decimal(0)
    for it in template.items:
        v = values.get(it.id) or {}
        raw = v.get("score")
        remark = (v.get("remark") or "").strip()[:200] or None
        if raw is None or raw == "":
            if it.is_active:
                rows.append((it, None, remark))
            continue
        s = Decimal(str(raw))
        mx = Decimal(1 if it.kind == "yes_no" else it.max_score)
        if s < 0 or s > mx:
            raise HTTPException(422, f"“{it.label}” must be between 0 and {mx}")
        if it.kind == "yes_no" and s not in (0, 1):
            raise HTTPException(422, f"“{it.label}” is yes (1) or no (0)")
        rows.append((it, s, remark))
        got += s / mx
        out_of += 1
    if out_of == 0:
        raise HTTPException(422, "Score at least one item")
    return rows, _q(got * 100 / out_of)


def save_inspection(db, insp: Inspection, template: InspectionTemplate, values: dict[int, dict]) -> Inspection:
    rows, pct = score(template, values)
    insp.percent = pct
    insp.scores.clear()
    db.flush()
    for it, s, remark in rows:
        insp.scores.append(InspectionScore(item_id=it.id, score=s, remark=remark))
    db.flush()
    return insp


def save_observations(db, campus_id: int, session_id: int, section: Section, on: date, category: str,
                      rows: list[dict], user_id: int) -> int:
    if category not in OBSERVATION_CATEGORIES:
        raise HTTPException(422, "Unknown category")
    on_roll = {st.id for _, st in roster(db, section.id, session_id)}
    existing = {o.student_id: o for o in db.scalars(select(StudentObservation).where(
        StudentObservation.section_id == section.id, StudentObservation.obs_date == on,
        StudentObservation.category == category))}
    n = 0
    for r in rows:
        sid = r["student_id"]
        if sid not in on_roll:
            raise HTTPException(422, "A student in the list is not on this section's roll")
        rating = r.get("rating")
        remark = (r.get("remark") or "").strip()[:200] or None
        cur = existing.get(sid)
        if not rating:
            if cur:
                db.delete(cur)
                n += 1
            continue
        if rating not in OBSERVATION_RATINGS:
            raise HTTPException(422, f"Unknown rating {rating}")
        if cur is None:
            db.add(StudentObservation(campus_id=campus_id, session_id=session_id, section_id=section.id,
                                      student_id=sid, obs_date=on, category=category, rating=rating,
                                      remark=remark, recorded_by_id=user_id))
            n += 1
        elif (cur.rating, cur.remark) != (rating, remark):
            cur.rating, cur.remark, cur.recorded_by_id = rating, remark, user_id
            n += 1
    db.flush()
    return n


def observation_grid(db, section_id: int, category: str, dates: list[date]) -> dict:
    out: dict = defaultdict(dict)
    if not dates:
        return out
    for o in db.scalars(select(StudentObservation).where(
            StudentObservation.section_id == section_id, StudentObservation.category == category,
            StudentObservation.obs_date.between(min(dates), max(dates)))):
        out[o.student_id][o.obs_date] = o
    return out


def student_progress(db, student_id: int, start: date, end: date) -> dict:
    """Counts per category and rating for one student (individual progress)."""
    out: dict = {c: {r: 0 for r in OBSERVATION_RATINGS} for c in OBSERVATION_CATEGORIES}
    for c, r, n in db.execute(select(StudentObservation.category, StudentObservation.rating, func.count())
                              .where(StudentObservation.student_id == student_id,
                                     StudentObservation.obs_date.between(start, end))
                              .group_by(StudentObservation.category, StudentObservation.rating)).all():
        out[c][r] = n
    return out


def teacher_performance(db, campus_id: int, start: date, end: date, employee_id: int | None = None) -> list[dict]:
    q = select(Employee).where(Employee.campus_id == campus_id, Employee.deleted_at.is_(None),
                               Employee.employee_type == "teaching")
    q = q.where(Employee.id == employee_id) if employee_id else q.where(Employee.status == "active")
    out = []
    for e in db.scalars(q.order_by(Employee.full_name)):
        insp = list(db.scalars(select(Inspection).where(Inspection.employee_id == e.id,
                                                        Inspection.inspection_date.between(start, end))))
        pcts = [i.percent for i in insp if i.percent is not None]
        syllabus = []
        for i in insp:
            for s in i.scores:
                it = db.get(InspectionItem, s.item_id)
                if it.category == "syllabus" and s.score is not None:
                    syllabus.append(s.score * 100 / it.max_score)
        att = dict(db.execute(select(EmployeeAttendance.status, func.count()).where(
            EmployeeAttendance.employee_id == e.id, EmployeeAttendance.date.between(start, end))
            .group_by(EmployeeAttendance.status)).all())
        marked = sum(att.get(k, 0) for k in ("present", "late", "half_day", "absent", "leave"))
        on_time = att.get("present", 0)
        ev = db.scalar(select(StaffEvaluation).where(StaffEvaluation.employee_id == e.id,
                                                     StaffEvaluation.eval_date.between(start, end))
                       .order_by(StaffEvaluation.eval_date.desc()))
        hw = db.scalar(select(func.count()).select_from(Homework).where(
            Homework.employee_id == e.id, Homework.assigned_on.between(start, end))) or 0
        out.append({
            "employee_id": e.id, "name": e.full_name, "designation": e.designation,
            "inspections": len(insp),
            "inspection_avg": float(_q(sum(pcts) / len(pcts))) if pcts else None,
            "syllabus_avg": float(_q(sum(syllabus) / len(syllabus))) if syllabus else None,
            "days_marked": marked, "late": att.get("late", 0), "absent": att.get("absent", 0),
            "leave": att.get("leave", 0),
            "punctuality": float(_q(Decimal(on_time) * 100 / (on_time + att.get("late", 0))))
            if on_time + att.get("late", 0) else None,
            "evaluation": float(ev.percent) if ev else None,
            "homework_given": hw,
        })
    return out
