"""Staff rules: working days, leave (balances, overlap, approval → attendance → payroll),
separations and performance evaluations."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import and_, select

from app.models import (
    AcademicSession,
    CalendarEvent,
    Employee,
    EmployeeAttendance,
    PayrollRun,
    SchoolProfile,
    Section,
    TeacherAssignment,
    User,
)
from app.models.staff import (
    DEFAULT_EVALUATION_CRITERIA,
    DEFAULT_LEAVE_TYPES,
    EmployeeSeparation,
    LeaveApplication,
    LeaveType,
)
from app.models.timetable import DEFAULT_WORKING_DAYS, TimetableAllocation, TimetableEntry
from app.services.common import next_number

ACTIVE_LEAVE = ("pending", "approved")


def ensure_defaults(db, campus_id: int) -> None:
    if db.scalar(select(LeaveType.id).where(LeaveType.campus_id == campus_id).limit(1)) is None:
        for code, name, name_ur, days, paid in DEFAULT_LEAVE_TYPES:
            db.add(LeaveType(campus_id=campus_id, code=code, name=name, name_ur=name_ur,
                             days_per_year=days, is_paid=paid))
        db.flush()


def _profile(db, campus_id: int) -> SchoolProfile | None:
    return db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id))


def working_days(db, campus_id: int) -> list[int]:
    p = _profile(db, campus_id)
    days = (p.extra or {}).get("working_days") if p else None
    return sorted(days) if days else list(DEFAULT_WORKING_DAYS)


def evaluation_criteria(db, campus_id: int) -> list[dict]:
    p = _profile(db, campus_id)
    crit = (p.extra or {}).get("evaluation_criteria") if p else None
    return crit or [{"key": k, "label": label, "max": m} for k, label, m in DEFAULT_EVALUATION_CRITERIA]


def holidays(db, campus_id: int, start: date, end: date) -> set[date]:
    out: set[date] = set()
    for ev in db.scalars(select(CalendarEvent).where(
            CalendarEvent.campus_id == campus_id, CalendarEvent.is_holiday.is_(True),
            CalendarEvent.start_date <= end, CalendarEvent.end_date >= start)):
        d = max(ev.start_date, start)
        while d <= min(ev.end_date, end):
            out.add(d)
            d += timedelta(days=1)
    return out


def school_days(db, campus_id: int, start: date, end: date) -> list[date]:
    """Working weekdays between two dates, excluding holidays on the school calendar."""
    wd = set(working_days(db, campus_id))
    off = holidays(db, campus_id, start, end)
    out, d = [], start
    while d <= end:
        if d.weekday() in wd and d not in off:
            out.append(d)
        d += timedelta(days=1)
    return out


def leave_year(db, campus_id: int, on: date) -> tuple[date, date]:
    """Leave balances run per academic session (falls back to the calendar year)."""
    s = db.scalar(select(AcademicSession).where(AcademicSession.campus_id == campus_id,
                                                AcademicSession.start_date <= on, AcademicSession.end_date >= on))
    return (s.start_date, s.end_date) if s else (date(on.year, 1, 1), date(on.year, 12, 31))


def used_days(db, employee_id: int, leave_type_id: int, start: date, end: date,
              statuses=("approved",), exclude_id: int | None = None) -> int:
    q = select(LeaveApplication).where(LeaveApplication.employee_id == employee_id,
                                       LeaveApplication.leave_type_id == leave_type_id,
                                       LeaveApplication.status.in_(statuses),
                                       LeaveApplication.start_date <= end, LeaveApplication.end_date >= start)
    if exclude_id:
        q = q.where(LeaveApplication.id != exclude_id)
    return sum(a.days for a in db.scalars(q))


def balances(db, campus_id: int, employee: Employee, on: date) -> list[dict]:
    y0, y1 = leave_year(db, campus_id, on)
    out = []
    for t in db.scalars(select(LeaveType).where(LeaveType.campus_id == campus_id, LeaveType.is_active.is_(True))
                        .order_by(LeaveType.id)):
        used = used_days(db, employee.id, t.id, y0, y1)
        pending = used_days(db, employee.id, t.id, y0, y1, statuses=("pending",))
        out.append({"leave_type_id": t.id, "code": t.code, "name": t.name, "is_paid": t.is_paid,
                    "entitled": t.days_per_year or None, "used": used, "pending": pending,
                    "remaining": (t.days_per_year - used) if t.days_per_year else None})
    return out


def _check_new(db, campus_id: int, emp: Employee, t: LeaveType, start: date, end: date,
               exclude_id: int | None = None) -> int:
    if end < start:
        raise HTTPException(422, "The leave cannot end before it starts")
    if (end - start).days > 365:
        raise HTTPException(422, "A single application can cover at most a year")
    if emp.status != "active":
        raise HTTPException(409, f"{emp.full_name} is no longer active")
    if not t.is_active:
        raise HTTPException(422, f"{t.name} is no longer offered")
    days = len(school_days(db, campus_id, start, end))
    if days == 0:
        raise HTTPException(422, "There are no working days in this period (weekly off days and holidays are not counted)")
    clash = db.scalar(select(LeaveApplication).where(
        LeaveApplication.employee_id == emp.id, LeaveApplication.status.in_(ACTIVE_LEAVE),
        LeaveApplication.start_date <= end, LeaveApplication.end_date >= start,
        *([LeaveApplication.id != exclude_id] if exclude_id else [])))
    if clash:
        raise HTTPException(409, f"Overlaps leave {clash.leave_no} ({clash.start_date:%d-%m-%Y} to {clash.end_date:%d-%m-%Y})")
    if t.days_per_year:
        y0, y1 = leave_year(db, campus_id, start)
        if not y0 <= end <= y1:
            raise HTTPException(422, "Split the leave at the end of the academic session; balances are per session")
        taken = used_days(db, emp.id, t.id, y0, y1, statuses=ACTIVE_LEAVE, exclude_id=exclude_id)
        if taken + days > t.days_per_year:
            left = max(t.days_per_year - taken, 0)
            raise HTTPException(422, f"Only {left} day(s) of {t.name} left this session (including pending requests); "
                                     f"this request needs {days}")
    return days


def apply_leave(db, campus_id: int, emp: Employee, t: LeaveType, start: date, end: date, reason: str,
                user_id: int) -> LeaveApplication:
    db.scalar(select(Employee).where(Employee.id == emp.id).with_for_update())  # one request at a time per person
    days = _check_new(db, campus_id, emp, t, start, end)
    n = next_number(db, campus_id, f"leave-{start.year}")
    a = LeaveApplication(campus_id=campus_id, leave_no=f"LV-{start.year}-{n:04d}", employee_id=emp.id,
                         leave_type_id=t.id, start_date=start, end_date=end, days=days, reason=reason,
                         status="pending", applied_by_id=user_id, attendance_log={})
    db.add(a)
    db.flush()
    return a


def _payroll_locked(db, campus_id: int, start: date, end: date) -> list[str]:
    periods = set()
    d = start.replace(day=1)
    while d <= end:
        periods.add(f"{d:%Y-%m}")
        d = (d + timedelta(days=32)).replace(day=1)
    return sorted(db.scalars(select(PayrollRun.period).where(
        PayrollRun.campus_id == campus_id, PayrollRun.period.in_(periods), PayrollRun.status == "approved")))


def _lock(db, app_id: int) -> LeaveApplication:
    a = db.scalar(select(LeaveApplication).where(LeaveApplication.id == app_id).with_for_update())
    if a is None:
        raise HTTPException(404, "Leave application not found")
    return a


def approve_leave(db, campus_id: int, app_id: int, user: User, note: str | None) -> LeaveApplication:
    a = _lock(db, app_id)
    if a.campus_id != campus_id:
        raise HTTPException(404, "Leave application not found")
    if a.status != "pending":
        raise HTTPException(409, f"This application is already {a.status}")
    emp = db.get(Employee, a.employee_id)
    if emp.user_id == user.id:
        raise HTTPException(403, "You cannot approve your own leave")
    t = db.get(LeaveType, a.leave_type_id)
    a.days = _check_new(db, campus_id, emp, t, a.start_date, a.end_date, exclude_id=a.id)
    locked = _payroll_locked(db, campus_id, a.start_date, a.end_date)
    if locked:
        raise HTTPException(409, f"Payroll for {', '.join(locked)} is already approved; reopen it first or adjust the dates")
    days = school_days(db, campus_id, a.start_date, a.end_date)
    existing = {r.date: r for r in db.scalars(select(EmployeeAttendance).where(
        EmployeeAttendance.employee_id == emp.id, EmployeeAttendance.date.in_(days)))}
    worked = sorted(d for d, r in existing.items() if r.status in ("present", "late", "half_day"))
    if worked:
        raise HTTPException(409, "Attendance shows the employee worked on " + ", ".join(f"{d:%d-%m-%Y}" for d in worked)
                                 + "; correct the attendance or the dates first")
    status = "leave" if t.is_paid else "absent"
    log: dict[str, str | None] = {}
    for d in days:
        r = existing.get(d)
        if r is None:
            db.add(EmployeeAttendance(campus_id=campus_id, employee_id=emp.id, date=d, status=status,
                                      remarks=f"{t.name} {a.leave_no}", marked_by_id=user.id))
            log[d.isoformat()] = None
        else:
            log[d.isoformat()] = r.status
            r.status, r.remarks, r.marked_by_id = status, f"{t.name} {a.leave_no}", user.id
    a.attendance_log = log
    a.status, a.reviewed_by_id, a.reviewed_at, a.review_note = "approved", user.id, datetime.now(UTC), note
    db.flush()
    return a


def reject_leave(db, campus_id: int, app_id: int, user: User, note: str) -> LeaveApplication:
    a = _lock(db, app_id)
    if a.campus_id != campus_id:
        raise HTTPException(404, "Leave application not found")
    if a.status != "pending":
        raise HTTPException(409, f"This application is already {a.status}")
    if db.get(Employee, a.employee_id).user_id == user.id:
        raise HTTPException(403, "You cannot decide your own leave")
    a.status, a.reviewed_by_id, a.reviewed_at, a.review_note = "rejected", user.id, datetime.now(UTC), note
    db.flush()
    return a


def cancel_leave(db, campus_id: int, app_id: int, user: User, note: str | None) -> LeaveApplication:
    """Pending: withdrawn. Approved: attendance written for it is restored exactly (refused when
    payroll for those months is already approved)."""
    a = _lock(db, app_id)
    if a.campus_id != campus_id:
        raise HTTPException(404, "Leave application not found")
    if a.status not in ACTIVE_LEAVE:
        raise HTTPException(409, f"This application is already {a.status}")
    if a.status == "approved":
        locked = _payroll_locked(db, campus_id, a.start_date, a.end_date)
        if locked:
            raise HTTPException(409, f"Payroll for {', '.join(locked)} is already approved; it cannot change now")
        dates = [date.fromisoformat(k) for k in (a.attendance_log or {})]
        rows = {r.date: r for r in db.scalars(select(EmployeeAttendance).where(
            EmployeeAttendance.employee_id == a.employee_id, EmployeeAttendance.date.in_(dates)))}
        for k, prev in (a.attendance_log or {}).items():
            r = rows.get(date.fromisoformat(k))
            if r is None or not (r.remarks or "").endswith(a.leave_no):
                continue  # changed by hand since: leave it as it is now
            if prev is None:
                db.delete(r)
            else:
                r.status, r.remarks = prev, None
    a.status, a.reviewed_at = "cancelled", datetime.now(UTC)
    a.review_note = note or a.review_note
    if not a.reviewed_by_id:
        a.reviewed_by_id = user.id
    db.flush()
    return a


def on_leave(db, campus_id: int, on: date) -> set[int]:
    return set(db.scalars(select(LeaveApplication.employee_id).where(
        LeaveApplication.campus_id == campus_id, LeaveApplication.status == "approved",
        LeaveApplication.start_date <= on, LeaveApplication.end_date >= on)))


# ---------------------------------------------------------------- separation
def separate(db, campus_id: int, emp: Employee, *, kind: str, notice_date: date, last_working_day: date,
             reason: str, clearance_notes: str | None, user_id: int, today: date) -> tuple[EmployeeSeparation, dict]:
    if emp.status != "active":
        raise HTTPException(409, f"{emp.full_name} is already {emp.status}")
    if last_working_day < notice_date:
        raise HTTPException(422, "The last working day cannot be before the notice date")
    if last_working_day < emp.joining_date:
        raise HTTPException(422, "The last working day is before the joining date")
    sep = EmployeeSeparation(campus_id=campus_id, employee_id=emp.id, kind=kind, notice_date=notice_date,
                             last_working_day=last_working_day, reason=reason, clearance_notes=clearance_notes,
                             recorded_by_id=user_id)
    db.add(sep)
    emp.status = "terminated" if kind == "termination" else "resigned"
    emp.leaving_date = last_working_day
    effects = {"login_disabled": False, "timetable_periods_cleared": 0, "class_teacher_of": [],
               "pending_leave_cancelled": 0}
    # pending leave after the last day is moot
    for a in db.scalars(select(LeaveApplication).where(LeaveApplication.employee_id == emp.id,
                                                       LeaveApplication.status == "pending",
                                                       LeaveApplication.start_date > last_working_day)):
        a.status, a.review_note, a.reviewed_at = "cancelled", "Employee left", datetime.now(UTC)
        effects["pending_leave_cancelled"] += 1
    if last_working_day < today:  # already gone: free their periods and classes now
        effects.update(release_duties(db, campus_id, emp))
        if emp.user_id:
            u = db.get(User, emp.user_id)
            if u and u.is_active:
                u.is_active = False
                u.token_version += 1
                effects["login_disabled"] = True
    db.flush()
    return sep, effects


def finalize_separations(db, campus_id: int, today: date) -> int:
    """Once a leaver's last working day has passed: free their periods and classes and close
    their login. Runs at start-up and whenever separations are listed (idempotent)."""
    n = 0
    for sep in db.scalars(select(EmployeeSeparation).where(EmployeeSeparation.campus_id == campus_id,
                                                           EmployeeSeparation.cancelled_at.is_(None),
                                                           EmployeeSeparation.last_working_day < today)):
        emp = db.get(Employee, sep.employee_id)
        if emp.status == "active":
            continue
        changed = release_duties(db, campus_id, emp)
        if emp.user_id:
            u = db.get(User, emp.user_id)
            if u and u.is_active:
                u.is_active = False
                u.token_version += 1
                n += 1
        n += changed["timetable_periods_cleared"] + len(changed["class_teacher_of"])
    db.flush()
    return n


def release_duties(db, campus_id: int, emp: Employee) -> dict:
    n = 0
    for e in db.scalars(select(TimetableEntry).where(TimetableEntry.employee_id == emp.id)):
        e.employee_id = None
        n += 1
    for al in db.scalars(select(TimetableAllocation).where(TimetableAllocation.employee_id == emp.id)):
        al.employee_id = None
    secs = list(db.scalars(select(Section).where(Section.class_teacher_id == emp.id)))
    for s in secs:
        s.class_teacher_id = None
    for ta in db.scalars(select(TeacherAssignment).where(TeacherAssignment.employee_id == emp.id)):
        db.delete(ta)
    return {"timetable_periods_cleared": n, "class_teacher_of": [s.label for s in secs]}


def cancel_separation(db, sep: EmployeeSeparation, reason: str) -> Employee:
    if sep.cancelled_at:
        raise HTTPException(409, "This record is already cancelled")
    emp = db.get(Employee, sep.employee_id)
    latest = db.scalar(select(EmployeeSeparation).where(EmployeeSeparation.employee_id == emp.id,
                                                        EmployeeSeparation.cancelled_at.is_(None))
                       .order_by(EmployeeSeparation.id.desc()))
    if latest is None or latest.id != sep.id:
        raise HTTPException(409, "Only the latest separation can be cancelled")
    sep.cancelled_at, sep.cancel_reason = datetime.now(UTC), reason
    emp.status, emp.leaving_date = "active", None
    db.flush()
    return emp


# ---------------------------------------------------------------- evaluation
def score_evaluation(criteria: list[dict], scores: dict[str, Decimal]) -> tuple[list[dict], Decimal]:
    rows, total, out_of = [], Decimal(0), Decimal(0)
    for c in criteria:
        v = scores.get(c["key"])
        if v is None:
            raise HTTPException(422, f"Give a score for “{c['label']}”")
        v = Decimal(str(v))
        if v < 0 or v > c["max"]:
            raise HTTPException(422, f"“{c['label']}” must be between 0 and {c['max']}")
        rows.append({"key": c["key"], "label": c["label"], "max": c["max"], "score": float(v)})
        total += v
        out_of += Decimal(c["max"])
    unknown = set(scores) - {c["key"] for c in criteria}
    if unknown:
        raise HTTPException(422, "Unknown criteria: " + ", ".join(sorted(unknown)))
    pct = (total * 100 / out_of).quantize(Decimal("0.01"), ROUND_HALF_UP) if out_of else Decimal(0)
    return rows, pct


def validate_criteria(criteria: list[dict]) -> list[dict]:
    if not criteria:
        raise HTTPException(422, "Add at least one criterion")
    keys = set()
    out = []
    for c in criteria:
        key = str(c.get("key") or "").strip().lower().replace(" ", "_")
        label = str(c.get("label") or "").strip()
        mx = int(c.get("max") or 0)
        if not key or not label or not 1 <= mx <= 100:
            raise HTTPException(422, "Each criterion needs a name and a maximum score from 1 to 100")
        if key in keys:
            raise HTTPException(422, f"Duplicate criterion “{label}”")
        keys.add(key)
        out.append({"key": key[:30], "label": label[:80], "max": mx})
    return out


def employee_for_user(db, user_id: int) -> Employee | None:
    return db.scalar(select(Employee).where(Employee.user_id == user_id, Employee.deleted_at.is_(None)))


def attendance_summary(db, employee_id: int, start: date, end: date) -> dict:
    rows = db.scalars(select(EmployeeAttendance).where(
        and_(EmployeeAttendance.employee_id == employee_id, EmployeeAttendance.date.between(start, end))))
    t = {k: 0 for k in ("present", "absent", "leave", "late", "half_day", "holiday")}
    for r in rows:
        t[r.status] = t.get(r.status, 0) + 1
    marked = t["present"] + t["late"] + t["half_day"] + t["absent"] + t["leave"]
    pct = (Decimal(t["present"] + t["late"]) + Decimal(t["half_day"]) / 2) * 100 / marked if marked else None
    return {**t, "percentage": float(pct.quantize(Decimal("0.1"))) if pct is not None else None}
