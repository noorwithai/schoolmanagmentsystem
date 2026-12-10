"""Real-time dashboard statistics (all values computed from the database)."""
from __future__ import annotations

from collections import Counter as Tally
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import extract, func, select

from app.api.deps import Ctx, require
from app.models import (
    AuditLog,
    CalendarEvent,
    Employee,
    EmployeeAttendance,
    Enrollment,
    FeeInvoice,
    FeePayment,
    SchoolClass,
    Section,
    Student,
    StudentAttendance,
    User,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _d(v) -> str:
    return str(Decimal(str(v or 0)).quantize(Decimal("0.01")))


@router.get("")
def dashboard(ctx: Ctx = Depends(require("dashboard.view"))):
    db, cid = ctx.db, ctx.campus_id
    today = date.today()
    sess = ctx.current_session()
    month_start = today.replace(day=1)
    period = today.strftime("%Y-%m")
    can_fin = ctx.has("fees.view")

    active_students = (select(func.count()).select_from(Student)
                       .where(Student.campus_id == cid, Student.deleted_at.is_(None),
                              Student.status == "active"))
    staff_q = select(Employee.employee_type, func.count()).where(
        Employee.campus_id == cid, Employee.deleted_at.is_(None), Employee.status == "active"
    ).group_by(Employee.employee_type)
    staff = dict(db.execute(staff_q).all())

    att = Tally(dict(db.execute(select(StudentAttendance.status, func.count()).where(
        StudentAttendance.campus_id == cid, StudentAttendance.date == today)
        .group_by(StudentAttendance.status)).all()))
    emp_att = Tally(dict(db.execute(select(EmployeeAttendance.status, func.count()).where(
        EmployeeAttendance.campus_id == cid, EmployeeAttendance.date == today)
        .group_by(EmployeeAttendance.status)).all()))

    distribution = db.execute(
        select(SchoolClass.name, func.count(Enrollment.id))
        .select_from(SchoolClass)
        .join(Section, Section.class_id == SchoolClass.id)
        .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active")
              & (Enrollment.session_id == sess.id), isouter=True)
        .where(SchoolClass.campus_id == cid, SchoolClass.is_active.is_(True))
        .group_by(SchoolClass.id, SchoolClass.name, SchoolClass.display_order)
        .order_by(SchoolClass.display_order)).all()

    finance: dict = {}
    if can_fin:
        posted = (FeePayment.campus_id == cid, FeePayment.status == "posted")
        month_collection = db.scalar(select(func.sum(FeePayment.amount)).where(
            *posted, FeePayment.paid_on >= month_start, FeePayment.paid_on <= today))
        today_collection = db.scalar(select(func.sum(FeePayment.amount)).where(
            *posted, FeePayment.paid_on == today))
        open_inv = db.execute(select(
            func.coalesce(func.sum(FeeInvoice.net_amount + FeeInvoice.fine_amount - FeeInvoice.paid_amount), 0),
            func.count()).where(FeeInvoice.campus_id == cid,
                                FeeInvoice.status.in_(("unpaid", "partial")))).one()
        billed_month = db.scalar(select(func.sum(FeeInvoice.net_amount)).where(
            FeeInvoice.campus_id == cid, FeeInvoice.period == period,
            FeeInvoice.status != "cancelled"))
        # last 12 months of collections
        start12 = (month_start - timedelta(days=330)).replace(day=1)
        monthly = db.execute(select(extract("year", FeePayment.paid_on), extract("month", FeePayment.paid_on),
                                    func.sum(FeePayment.amount))
                             .where(*posted, FeePayment.paid_on >= start12)
                             .group_by(extract("year", FeePayment.paid_on),
                                       extract("month", FeePayment.paid_on))).all()
        by_month = {(int(y), int(m)): v for y, m, v in monthly}
        series, y, m = [], start12.year, start12.month
        for _ in range(12):
            series.append({"month": f"{y}-{m:02d}", "collection": _d(by_month.get((y, m)))})
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        from app.services.finance import month_totals
        income, expenses = month_totals(db, cid, month_start, today)  # accounts module, cash basis
        finance = {
            "month_collection": _d(month_collection), "today_collection": _d(today_collection),
            "pending_fees": _d(open_inv[0]), "pending_vouchers": open_inv[1],
            "billed_this_month": _d(billed_month), "revenue_series": series,
            "total_income": _d(income), "total_expenses": _d(expenses),
            "net_balance": _d(income - expenses),
        }

    upcoming = db.scalars(select(CalendarEvent).where(
        CalendarEvent.campus_id == cid, CalendarEvent.end_date >= today,
        CalendarEvent.start_date <= today + timedelta(days=45))
        .order_by(CalendarEvent.start_date).limit(8)).all()

    # birthdays in the next 7 days (month/day match handles year rollover)
    upcoming_days = [(today + timedelta(days=i)) for i in range(7)]
    bday_students = []
    for st in db.scalars(select(Student).where(
            Student.campus_id == cid, Student.deleted_at.is_(None), Student.status == "active",
            extract("month", Student.date_of_birth).in_({d.month for d in upcoming_days}))):
        for d in upcoming_days:
            if (st.date_of_birth.month, st.date_of_birth.day) == (d.month, d.day):
                bday_students.append({"id": st.id, "name": st.full_name, "date": d,
                                      "age": d.year - st.date_of_birth.year, "type": "student"})
    for e in db.scalars(select(Employee).where(
            Employee.campus_id == cid, Employee.deleted_at.is_(None), Employee.status == "active",
            Employee.date_of_birth.is_not(None))):
        for d in upcoming_days:
            if (e.date_of_birth.month, e.date_of_birth.day) == (d.month, d.day):
                bday_students.append({"id": e.id, "name": e.full_name, "date": d,
                                      "age": d.year - e.date_of_birth.year, "type": "staff"})
    bday_students.sort(key=lambda b: b["date"])

    new_admissions = db.scalar(select(func.count()).select_from(Student).where(
        Student.campus_id == cid, Student.deleted_at.is_(None), Student.admission_date >= month_start))
    recent_admissions = db.scalars(select(Student).where(
        Student.campus_id == cid, Student.deleted_at.is_(None))
        .order_by(Student.admission_date.desc(), Student.id.desc()).limit(5)).all()

    activities = []
    if ctx.has("audit.view"):
        users = dict(db.execute(select(User.id, User.full_name)).all())
        activities = [{"at": a.created_at, "user": users.get(a.user_id), "action": a.action,
                       "entity": a.entity_type, "summary": a.summary}
                      for a in db.scalars(select(AuditLog).where(AuditLog.campus_id == cid)
                                          .order_by(AuditLog.id.desc()).limit(10))]

    total_students = db.scalar(active_students) or 0
    marked = sum(att.values())
    return {
        "session": {"id": sess.id, "name": sess.name},
        "counts": {
            "students": total_students,
            "teachers": staff.get("teaching", 0),
            "staff": staff.get("non_teaching", 0),
            "classes": db.scalar(select(func.count()).select_from(SchoolClass).where(
                SchoolClass.campus_id == cid, SchoolClass.is_active.is_(True))) or 0,
            "sections": db.scalar(select(func.count()).select_from(Section).where(
                Section.campus_id == cid, Section.is_active.is_(True))) or 0,
            "new_admissions_this_month": new_admissions or 0,
        },
        "attendance_today": {
            "marked": marked, "present": att["present"] + att["late"], "absent": att["absent"],
            "leave": att["leave"], "late": att["late"], "half_day": att["half_day"],
            "not_marked": max(total_students - marked, 0),
            "percentage": round(100 * (att["present"] + att["late"] + 0.5 * att["half_day"]) /
                                (marked - att["holiday"]), 1) if marked - att["holiday"] > 0 else None,
            "staff_present": emp_att["present"] + emp_att["late"], "staff_absent": emp_att["absent"],
        },
        "finance": finance,
        "class_distribution": [{"class_name": n, "students": c} for n, c in distribution],
        "upcoming_events": [{"id": e.id, "title": e.title, "type": e.event_type,
                             "start_date": e.start_date, "end_date": e.end_date,
                             "is_holiday": e.is_holiday} for e in upcoming],
        "birthdays": bday_students[:10],
        "recent_admissions": [{"id": s.id, "name": s.full_name, "admission_no": s.admission_no,
                               "admission_date": s.admission_date} for s in recent_admissions],
        "recent_activities": activities,
    }
