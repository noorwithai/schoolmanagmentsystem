"""Student and employee attendance, monthly registers, corrections with approval."""
from __future__ import annotations

import calendar
from collections import Counter as Tally
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select

from app.api.deps import Ctx, require
from app.models import (
    AttendanceCorrection,
    CalendarEvent,
    Employee,
    EmployeeAttendance,
    Enrollment,
    SchoolClass,
    SchoolProfile,
    Section,
    Student,
    StudentAttendance,
)
from app.models.attendance import ATTENDANCE_STATUSES
from app.services.common import audit_ctx
from app.services.messaging import queue_for_student_guardians

router = APIRouter(prefix="/attendance", tags=["attendance"])
STATUS_RE = "^(" + "|".join(ATTENDANCE_STATUSES) + ")$"


def attendance_percentage(tally: Tally) -> float | None:
    """present/late = 1, half_day = 0.5; holidays excluded from working days."""
    working = sum(v for k, v in tally.items() if k != "holiday")
    if working == 0:
        return None
    attended = tally["present"] + tally["late"] + 0.5 * tally["half_day"]
    return round(100 * attended / working, 1)


def _holiday_on(ctx: Ctx, d: date) -> CalendarEvent | None:
    return ctx.db.scalar(select(CalendarEvent).where(
        CalendarEvent.campus_id == ctx.campus_id, CalendarEvent.is_holiday.is_(True),
        CalendarEvent.start_date <= d, CalendarEvent.end_date >= d))


def _roster(ctx: Ctx, section_id: int, session_id: int, on: date | None = None) -> list[tuple[Enrollment, Student]]:
    stmt = (select(Enrollment, Student).join(Student, Student.id == Enrollment.student_id)
            .where(Enrollment.section_id == section_id, Enrollment.session_id == session_id,
                   Student.deleted_at.is_(None)))
    if on is None:
        stmt = stmt.where(Enrollment.status == "active")
    else:  # everyone enrolled in the section on that date (keeps history correct)
        stmt = stmt.where(Enrollment.start_date <= on,
                          (Enrollment.end_date.is_(None)) | (Enrollment.end_date >= on))
    return list(ctx.db.execute(stmt.order_by(Enrollment.roll_no, Student.first_name)).all())


# ---------------------------------------------------------------- students: daily
@router.get("/students")
def get_daily(section_id: int, on: date = Query(alias="date"),
              ctx: Ctx = Depends(require("attendance.view"))):
    section = ctx.ensure_section_access(section_id)
    session = ctx.current_session()
    marks = {a.student_id: a for a in ctx.db.scalars(select(StudentAttendance).where(
        StudentAttendance.section_id == section_id, StudentAttendance.date == on))}
    holiday = _holiday_on(ctx, on)
    rows = []
    for enr, st in _roster(ctx, section_id, session.id, on):
        a = marks.get(st.id)
        rows.append({"student_id": st.id, "roll_no": enr.roll_no, "full_name": st.full_name,
                     "father_name": st.father_name, "admission_no": st.admission_no,
                     "status": a.status if a else None, "remarks": a.remarks if a else None,
                     "attendance_id": a.id if a else None})
    return {"section": section.label, "date": on, "is_marked": bool(marks),
            "holiday": holiday.title if holiday else None, "is_sunday": on.weekday() == 6,
            "students": rows}


class MarkRecord(BaseModel):
    student_id: int
    status: str = Field(pattern=STATUS_RE)
    remarks: str | None = Field(default=None, max_length=200)


class MarkIn(BaseModel):
    section_id: int
    date: date
    records: list[MarkRecord] = Field(min_length=1)
    notify_parents: bool = True


@router.post("/students")
def mark_students(body: MarkIn, ctx: Ctx = Depends(require("attendance.create"))):
    db = ctx.db
    section = ctx.ensure_section_access(body.section_id)
    session = ctx.current_session()
    today = date.today()
    if body.date > today:
        raise HTTPException(422, "Attendance cannot be marked for a future date")
    if not (session.start_date <= body.date <= session.end_date):
        raise HTTPException(422, "Date is outside the current academic session")
    roster = {st.id: st for _, st in _roster(ctx, section.id, session.id, body.date)}
    unknown = [r.student_id for r in body.records if r.student_id not in roster]
    if unknown:
        raise HTTPException(422, f"Students not in this section: {unknown}")
    existing = {a.student_id: a for a in db.scalars(select(StudentAttendance).where(
        StudentAttendance.student_id.in_([r.student_id for r in body.records]),
        StudentAttendance.date == body.date))}
    # Past records are locked: changes need approval unless the user can approve.
    if body.date < today and not ctx.has("attendance.approve"):
        changed = [r for r in body.records if r.student_id in existing
                   and existing[r.student_id].status != r.status]
        if changed:
            raise HTTPException(409, "Attendance for past dates is locked. Submit a correction "
                                     "request for approval instead.")
    created = updated = queued = 0
    profile = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    for r in body.records:
        a = existing.get(r.student_id)
        if a is None:
            a = StudentAttendance(campus_id=ctx.campus_id, student_id=r.student_id,
                                  section_id=section.id, session_id=session.id, date=body.date,
                                  status=r.status, remarks=r.remarks, marked_by_id=ctx.user.id)
            db.add(a)
            created += 1
        elif a.status != r.status or a.remarks != r.remarks:
            a.status, a.remarks, a.marked_by_id = r.status, r.remarks, ctx.user.id
            updated += 1
        if body.notify_parents and r.status in ("absent", "late") and body.date == today:
            st = roster[r.student_id]
            queued += queue_for_student_guardians(
                db, st, "absence_alert",
                {"student_name": st.full_name, "class_name": section.label, "status": r.status,
                 "date": body.date.strftime("%d-%m-%Y"),
                 "school_name": profile.school_name if profile else ""},
                dedupe=f"absence:{st.id}:{body.date}:{r.status}", user_id=ctx.user.id,
                related_type="student_attendance")
            a.parent_notified = True
    audit_ctx(ctx, "mark", "student_attendance", section.id,
              f"Marked attendance {section.label} {body.date}: {created} new, {updated} changed")
    db.commit()
    return {"created": created, "updated": updated, "alerts_queued": queued}


@router.get("/students/summary")
def daily_summary(on: date = Query(alias="date"), ctx: Ctx = Depends(require("attendance.view"))):
    """Class-wise summary for one day."""
    session = ctx.current_session()
    allowed = ctx.allowed_section_ids()
    strength = dict(ctx.db.execute(
        select(Enrollment.section_id, func.count()).where(
            Enrollment.session_id == session.id, Enrollment.status == "active")
        .group_by(Enrollment.section_id)).all())
    counts: dict[int, Tally] = {}
    for sec_id, status, n in ctx.db.execute(
            select(StudentAttendance.section_id, StudentAttendance.status, func.count())
            .where(StudentAttendance.campus_id == ctx.campus_id, StudentAttendance.date == on)
            .group_by(StudentAttendance.section_id, StudentAttendance.status)):
        counts.setdefault(sec_id, Tally())[status] = n
    out = []
    for sec in ctx.db.scalars(select(Section).join(SchoolClass).where(
            Section.campus_id == ctx.campus_id, Section.is_active.is_(True))
            .order_by(SchoolClass.display_order, Section.name)):
        if allowed is not None and sec.id not in allowed:
            continue
        t = counts.get(sec.id, Tally())
        out.append({"section_id": sec.id, "label": sec.label, "strength": strength.get(sec.id, 0),
                    "marked": sum(t.values()), **{s: t[s] for s in ATTENDANCE_STATUSES}})
    return out


# ---------------------------------------------------------------- monthly register
def monthly_register(ctx: Ctx, section_id: int, year: int, month: int) -> dict:
    section = ctx.ensure_section_access(section_id)
    session = ctx.current_session()
    days = calendar.monthrange(year, month)[1]
    first, last = date(year, month, 1), date(year, month, days)
    stmt = (select(Enrollment, Student).join(Student, Student.id == Enrollment.student_id)
            .where(Enrollment.section_id == section_id, Enrollment.session_id == session.id,
                   Student.deleted_at.is_(None), Enrollment.start_date <= last,
                   (Enrollment.end_date.is_(None)) | (Enrollment.end_date >= first))
            .order_by(Enrollment.roll_no, Student.first_name))
    roster = ctx.db.execute(stmt).all()
    marks: dict[int, dict[int, str]] = {}
    for a in ctx.db.scalars(select(StudentAttendance).where(
            StudentAttendance.section_id == section_id,
            StudentAttendance.date.between(first, last))):
        marks.setdefault(a.student_id, {})[a.date.day] = a.status
    holidays = {}
    for ev in ctx.db.scalars(select(CalendarEvent).where(
            CalendarEvent.campus_id == ctx.campus_id, CalendarEvent.is_holiday.is_(True),
            CalendarEvent.start_date <= last, CalendarEvent.end_date >= first)):
        d = max(ev.start_date, first)
        while d <= min(ev.end_date, last):
            holidays[d.day] = ev.title
            d += timedelta(days=1)
    rows = []
    for enr, st in roster:
        m = marks.get(st.id, {})
        t = Tally(m.values())
        rows.append({"student_id": st.id, "roll_no": enr.roll_no, "full_name": st.full_name,
                     "father_name": st.father_name, "days": {str(k): v for k, v in m.items()},
                     "totals": {s: t[s] for s in ATTENDANCE_STATUSES},
                     "percentage": attendance_percentage(t)})
    sundays = [d for d in range(1, days + 1) if date(year, month, d).weekday() == 6]
    return {"section": section.label, "section_id": section.id, "year": year, "month": month,
            "month_name": calendar.month_name[month], "days_in_month": days,
            "sundays": sundays, "holidays": {str(k): v for k, v in holidays.items()},
            "students": rows}


@router.get("/students/monthly")
def get_monthly(section_id: int, year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12),
                ctx: Ctx = Depends(require("attendance.view"))):
    return monthly_register(ctx, section_id, year, month)


@router.get("/students/register.pdf")
def register_pdf(section_id: int, year: int = Query(ge=2000, le=2100),
                 month: int = Query(ge=1, le=12), from_day: int = Query(1, ge=1, le=31),
                 to_day: int = Query(31, ge=1, le=31), blank: bool = False,
                 ctx: Ctx = Depends(require("attendance.print"))):
    """A4 landscape printable register; `blank=true` prints an empty register for manual use."""
    from app.services.pdf import attendance_register_pdf
    data = monthly_register(ctx, section_id, year, month)
    to_day = min(to_day, data["days_in_month"])
    if from_day > to_day:
        raise HTTPException(422, "from_day must be before to_day")
    pdf = attendance_register_pdf(ctx, data, from_day, to_day, blank)
    audit_ctx(ctx, "print", "attendance_register", section_id, f"Printed register {year}-{month:02d}")
    ctx.db.commit()
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="register_{section_id}_{year}_{month:02d}.pdf"'})


@router.get("/students/{student_id}/history")
def student_attendance_history(student_id: int, start: date | None = None, end: date | None = None,
                               ctx: Ctx = Depends(require("attendance.view"))):
    st = ctx.get_student(student_id)
    session = ctx.current_session()
    start = start or session.start_date
    end = end or min(date.today(), session.end_date)
    recs = ctx.db.scalars(select(StudentAttendance).where(
        StudentAttendance.student_id == st.id, StudentAttendance.date.between(start, end))
        .order_by(StudentAttendance.date.desc())).all()
    t = Tally(a.status for a in recs)
    monthly: dict[str, Tally] = {}
    for a in recs:
        monthly.setdefault(a.date.strftime("%Y-%m"), Tally())[a.status] += 1
    return {
        "student_id": st.id, "full_name": st.full_name, "start": start, "end": end,
        "totals": {s: t[s] for s in ATTENDANCE_STATUSES}, "percentage": attendance_percentage(t),
        "monthly": [{"month": k, "percentage": attendance_percentage(v),
                     **{s: v[s] for s in ATTENDANCE_STATUSES}} for k, v in sorted(monthly.items())],
        "records": [{"id": a.id, "date": a.date, "status": a.status, "remarks": a.remarks}
                    for a in recs],
    }


@router.get("/students/weekly")
def weekly_report(section_id: int, week_start: date, ctx: Ctx = Depends(require("attendance.view"))):
    ctx.ensure_section_access(section_id)
    session = ctx.current_session()
    week_end = week_start + timedelta(days=6)
    marks: dict[int, dict[str, str]] = {}
    for a in ctx.db.scalars(select(StudentAttendance).where(
            StudentAttendance.section_id == section_id,
            StudentAttendance.date.between(week_start, week_end))):
        marks.setdefault(a.student_id, {})[a.date.isoformat()] = a.status
    rows = []
    for enr, st in _roster(ctx, section_id, session.id):
        m = marks.get(st.id, {})
        t = Tally(m.values())
        rows.append({"student_id": st.id, "roll_no": enr.roll_no, "full_name": st.full_name,
                     "days": m, "percentage": attendance_percentage(t),
                     "absent": t["absent"], "late": t["late"]})
    return {"week_start": week_start, "week_end": week_end,
            "dates": [(week_start + timedelta(days=i)).isoformat() for i in range(7)],
            "students": rows}


# ---------------------------------------------------------------- corrections
class CorrectionIn(BaseModel):
    kind: str = Field(pattern=r"^(student|employee)$")
    attendance_id: int
    new_status: str = Field(pattern=STATUS_RE)
    reason: str = Field(min_length=3, max_length=300)


def _load_record(ctx: Ctx, kind: str, rid: int):
    model = StudentAttendance if kind == "student" else EmployeeAttendance
    rec = ctx.db.get(model, rid)
    if rec is None or rec.campus_id != ctx.campus_id:
        raise HTTPException(404, "Attendance record not found")
    if kind == "student":
        ctx.ensure_section_access(rec.section_id)
    return rec


@router.post("/corrections", status_code=201)
def request_correction(body: CorrectionIn, ctx: Ctx = Depends(require("attendance.edit"))):
    rec = _load_record(ctx, body.kind, body.attendance_id)
    if rec.status == body.new_status:
        raise HTTPException(422, "New status is the same as the current status")
    pending = ctx.db.scalar(select(AttendanceCorrection.id).where(
        AttendanceCorrection.kind == body.kind, AttendanceCorrection.attendance_id == rec.id,
        AttendanceCorrection.status == "pending"))
    if pending:
        raise HTTPException(409, "A correction for this record is already pending")
    c = AttendanceCorrection(campus_id=ctx.campus_id, kind=body.kind, attendance_id=rec.id,
                             old_status=rec.status, new_status=body.new_status, reason=body.reason,
                             requested_by_id=ctx.user.id)
    ctx.db.add(c)
    ctx.db.flush()
    audit_ctx(ctx, "request", "attendance_correction", c.id,
              f"Requested {rec.status} → {body.new_status} for {body.kind} record {rec.id}")
    ctx.db.commit()
    return {"id": c.id, "status": c.status}


@router.get("/corrections")
def list_corrections(status: str = "pending", ctx: Ctx = Depends(require("attendance.view"))):
    stmt = select(AttendanceCorrection).where(AttendanceCorrection.campus_id == ctx.campus_id)
    if status != "all":
        stmt = stmt.where(AttendanceCorrection.status == status)
    if not ctx.has("attendance.approve"):
        stmt = stmt.where(AttendanceCorrection.requested_by_id == ctx.user.id)
    out = []
    for c in ctx.db.scalars(stmt.order_by(AttendanceCorrection.id.desc()).limit(200)):
        if c.kind == "student":
            rec = ctx.db.get(StudentAttendance, c.attendance_id)
            who = ctx.db.get(Student, rec.student_id).full_name if rec else "?"
        else:
            rec = ctx.db.get(EmployeeAttendance, c.attendance_id)
            who = ctx.db.get(Employee, rec.employee_id).full_name if rec else "?"
        out.append({"id": c.id, "kind": c.kind, "name": who, "date": rec.date if rec else None,
                    "old_status": c.old_status, "new_status": c.new_status, "reason": c.reason,
                    "status": c.status, "created_at": c.created_at, "review_note": c.review_note})
    return out


class ReviewIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=300)


@router.post("/corrections/{correction_id}/review")
def review_correction(correction_id: int, body: ReviewIn,
                      ctx: Ctx = Depends(require("attendance.approve"))):
    c = ctx.db.get(AttendanceCorrection, correction_id)
    if c is None or c.campus_id != ctx.campus_id:
        raise HTTPException(404, "Correction not found")
    if c.status != "pending":
        raise HTTPException(409, f"Correction already {c.status}")
    if c.requested_by_id == ctx.user.id and "super_admin" not in ctx.roles:
        raise HTTPException(403, "You cannot approve your own correction request")
    c.status = "approved" if body.approve else "rejected"
    c.reviewed_by_id, c.reviewed_at, c.review_note = ctx.user.id, datetime.now(UTC), body.note
    if body.approve:
        rec = _load_record(ctx, c.kind, c.attendance_id)
        rec.status = c.new_status
    audit_ctx(ctx, c.status, "attendance_correction", c.id,
              f"{c.status.title()} correction {c.old_status} → {c.new_status}")
    ctx.db.commit()
    return {"id": c.id, "status": c.status}


# ---------------------------------------------------------------- employees
@router.get("/employees")
def get_employee_daily(on: date = Query(alias="date"),
                       ctx: Ctx = Depends(require("staff_attendance.view"))):
    marks = {a.employee_id: a for a in ctx.db.scalars(select(EmployeeAttendance).where(
        EmployeeAttendance.campus_id == ctx.campus_id, EmployeeAttendance.date == on))}
    emps = ctx.db.scalars(select(Employee).where(
        Employee.campus_id == ctx.campus_id, Employee.deleted_at.is_(None),
        Employee.status == "active", Employee.joining_date <= on).order_by(Employee.full_name))
    return {"date": on, "employees": [{
        "employee_id": e.id, "employee_no": e.employee_no, "full_name": e.full_name,
        "designation": e.designation, "employee_type": e.employee_type,
        "status": marks[e.id].status if e.id in marks else None,
        "check_in": marks[e.id].check_in if e.id in marks else None,
        "check_out": marks[e.id].check_out if e.id in marks else None,
        "remarks": marks[e.id].remarks if e.id in marks else None,
        "attendance_id": marks[e.id].id if e.id in marks else None,
    } for e in emps]}


class EmpRecord(BaseModel):
    employee_id: int
    status: str = Field(pattern=STATUS_RE)
    check_in: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    check_out: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    remarks: str | None = Field(default=None, max_length=200)


class EmpMarkIn(BaseModel):
    date: date
    records: list[EmpRecord] = Field(min_length=1)


@router.post("/employees")
def mark_employees(body: EmpMarkIn, ctx: Ctx = Depends(require("staff_attendance.create"))):
    if body.date > date.today():
        raise HTTPException(422, "Attendance cannot be marked for a future date")
    ids = [r.employee_id for r in body.records]
    valid = set(ctx.db.scalars(select(Employee.id).where(Employee.campus_id == ctx.campus_id,
                                                         Employee.id.in_(ids))))
    if set(ids) - valid:
        raise HTTPException(422, f"Unknown employees: {sorted(set(ids) - valid)}")
    existing = {a.employee_id: a for a in ctx.db.scalars(select(EmployeeAttendance).where(
        EmployeeAttendance.employee_id.in_(ids), EmployeeAttendance.date == body.date))}
    if body.date < date.today() and not ctx.has("staff_attendance.approve"):
        if any(r.employee_id in existing and existing[r.employee_id].status != r.status
               for r in body.records):
            raise HTTPException(409, "Past attendance is locked. Submit a correction request.")
    n = 0
    for r in body.records:
        a = existing.get(r.employee_id)
        if a is None:
            ctx.db.add(EmployeeAttendance(campus_id=ctx.campus_id, date=body.date,
                                          marked_by_id=ctx.user.id, **r.model_dump()))
        else:
            for k, v in r.model_dump().items():
                setattr(a, k, v)
        n += 1
    audit_ctx(ctx, "mark", "employee_attendance", None, f"Marked staff attendance {body.date} ({n})")
    ctx.db.commit()
    return {"saved": n}


@router.get("/employees/monthly")
def employee_monthly(year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12),
                     ctx: Ctx = Depends(require("staff_attendance.view"))):
    days = calendar.monthrange(year, month)[1]
    first, last = date(year, month, 1), date(year, month, days)
    marks: dict[int, dict[int, str]] = {}
    for a in ctx.db.scalars(select(EmployeeAttendance).where(
            EmployeeAttendance.campus_id == ctx.campus_id,
            and_(EmployeeAttendance.date >= first, EmployeeAttendance.date <= last))):
        marks.setdefault(a.employee_id, {})[a.date.day] = a.status
    rows = []
    for e in ctx.db.scalars(select(Employee).where(Employee.campus_id == ctx.campus_id,
                                                   Employee.deleted_at.is_(None))
                            .order_by(Employee.full_name)):
        m = marks.get(e.id, {})
        t = Tally(m.values())
        rows.append({"employee_id": e.id, "full_name": e.full_name, "designation": e.designation,
                     "days": {str(k): v for k, v in m.items()},
                     "totals": {s: t[s] for s in ATTENDANCE_STATUSES},
                     "percentage": attendance_percentage(t)})
    return {"year": year, "month": month, "days_in_month": days, "employees": rows}
