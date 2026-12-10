"""Parent portal: everything a parent may see about their own children, and nothing else.

Every child endpoint goes through `_child()`, which only accepts students linked to the signed-in
guardian (`Ctx.portal_student_ids`). Results are shown only once an exam is published.

Staff create and reset parent sign-ins through `accounts` (needs users.create).
"""
from __future__ import annotations

import re
import secrets
from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError

from app.api.deps import Ctx, require
from app.core.config import get_settings
from app.core.security import hash_password
from app.models import (
    AcademicSession,
    BellPeriod,
    BookCopy,
    CalendarEvent,
    Employee,
    Enrollment,
    Exam,
    ExamResult,
    FeeInvoice,
    FeePayment,
    Guardian,
    Homework,
    HomeworkAttachment,
    HomeworkSubmission,
    LibraryLoan,
    RefreshToken,
    Role,
    SchoolProfile,
    Section,
    Student,
    StudentAttendance,
    StudentGuardian,
    Subject,
    TimetableEntry,
    TransportAssignment,
    User,
    Vehicle,
)
from app.services.common import audit_ctx
from app.services.files import detect_mime

router = APIRouter(prefix="/portal", tags=["portal"])
accounts = APIRouter(prefix="/portal-accounts", tags=["portal"])

ZERO = Decimal("0")
OPEN = ("unpaid", "partial")
PRESENTISH = {"present", "late"}


def _s(v) -> str | None:
    return None if v is None else str(v)


def _pdf(data: bytes, name: str) -> Response:
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


# ---------------------------------------------------------------- access
def _child(ctx: Ctx, student_id: int) -> Student:
    """The student, if (and only if) it is one of the signed-in parent's children."""
    if student_id not in ctx.portal_student_ids():
        raise HTTPException(404, "Student not found")
    st = ctx.db.get(Student, student_id)
    if st is None or st.deleted_at or st.campus_id != ctx.campus_id:
        raise HTTPException(404, "Student not found")
    return st


def _session(ctx: Ctx) -> AcademicSession | None:
    return ctx.db.scalar(select(AcademicSession).where(
        AcademicSession.campus_id == ctx.campus_id, AcademicSession.is_current.is_(True)))


def _placement(ctx: Ctx, st: Student) -> tuple[Enrollment | None, Section | None]:
    sess = _session(ctx)
    if sess is None:
        return None, None
    enr = ctx.db.scalar(select(Enrollment).where(
        Enrollment.student_id == st.id, Enrollment.session_id == sess.id, Enrollment.status == "active"))
    return enr, (ctx.db.get(Section, enr.section_id) if enr else None)


def _class_name(sec: Section | None) -> str | None:
    return f"{sec.school_class.name} {sec.name}" if sec else None


# ---------------------------------------------------------------- summaries
def _attendance_counts(ctx: Ctx, student_id: int, start: date, end: date) -> dict:
    rows = ctx.db.scalars(select(StudentAttendance.status).where(
        StudentAttendance.student_id == student_id, StudentAttendance.date >= start, StudentAttendance.date <= end))
    counts: dict[str, int] = {}
    for s in rows:
        counts[s] = counts.get(s, 0) + 1
    marked = sum(counts.values())
    present = sum(n for s, n in counts.items() if s in PRESENTISH) + counts.get("half_day", 0) * 0.5
    return {"counts": counts, "marked": marked,
            "percentage": round(present * 100 / marked, 1) if marked else None}


def _fee_due(ctx: Ctx, student_id: int) -> tuple[Decimal, date | None]:
    rows = ctx.db.scalars(select(FeeInvoice).where(FeeInvoice.student_id == student_id, FeeInvoice.status.in_(OPEN)))
    due, nearest = ZERO, None
    for inv in rows:
        due += inv.net_amount - inv.paid_amount
        nearest = inv.due_date if nearest is None or inv.due_date < nearest else nearest
    return due, nearest


def _latest_result(ctx: Ctx, student_id: int) -> dict | None:
    row = ctx.db.execute(select(ExamResult, Exam).join(Exam, Exam.id == ExamResult.exam_id).where(
        ExamResult.student_id == student_id, Exam.status == "published")
        .order_by(Exam.end_date.desc(), Exam.id.desc()).limit(1)).first()
    if not row:
        return None
    r, e = row
    return {"exam_id": e.id, "exam": e.name, "percentage": _s(r.percentage), "grade": r.grade, "result": r.result,
            "section_position": r.section_position}


@router.get("/me")
def me(ctx: Ctx = Depends(require("portal.view"))):
    """The parent, the school, and a summary card for each child."""
    g = ctx.db.scalar(select(Guardian).where(Guardian.user_id == ctx.user.id))
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    today = date.today()
    month_start = today.replace(day=1)
    children = []
    for sid in sorted(ctx.portal_student_ids()):
        st = ctx.db.get(Student, sid)
        if st is None or st.deleted_at or st.campus_id != ctx.campus_id:
            continue
        enr, sec = _placement(ctx, st)
        today_mark = ctx.db.scalar(select(StudentAttendance.status).where(
            StudentAttendance.student_id == st.id, StudentAttendance.date == today))
        due, due_date = _fee_due(ctx, st.id)
        children.append({
            "id": st.id, "name": st.full_name, "admission_no": st.admission_no, "status": st.status,
            "gender": st.gender, "class_name": _class_name(sec), "roll_no": enr.roll_no if enr else None,
            "has_photo": bool(st.photo_path),
            "today": today_mark, "attendance_month": _attendance_counts(ctx, st.id, month_start, today),
            "fee_due": str(due), "fee_due_date": due_date, "latest_result": _latest_result(ctx, st.id),
        })
    return {
        "guardian": {"name": g.full_name if g else ctx.user.full_name, "phone": g.phone if g else None},
        "school": {"name": p.school_name if p else "School", "phone": p.phone if p else None,
                   "currency": p.currency if p else "PKR"},
        "must_change_password": ctx.user.must_change_password,
        "children": children,
    }


@router.get("/children/{student_id}/photo")
def photo(student_id: int, ctx: Ctx = Depends(require("portal.view"))):
    st = _child(ctx, student_id)
    path = get_settings().upload_dir / st.photo_path if st.photo_path else None
    if path is None or not path.is_file():
        raise HTTPException(404, "No photo")
    return FileResponse(path, media_type=detect_mime(path))


# ---------------------------------------------------------------- attendance
@router.get("/children/{student_id}/attendance")
def attendance(student_id: int, month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
               ctx: Ctx = Depends(require("portal.view"))):
    st = _child(ctx, student_id)
    today = date.today()
    y, m = (int(month[:4]), int(month[5:])) if month else (today.year, today.month)
    if not 1 <= m <= 12:
        raise HTTPException(422, "Invalid month")
    start, end = date(y, m, 1), date(y, m, monthrange(y, m)[1])
    days = [{"date": d, "status": s, "remarks": r} for d, s, r in ctx.db.execute(
        select(StudentAttendance.date, StudentAttendance.status, StudentAttendance.remarks).where(
            StudentAttendance.student_id == st.id, StudentAttendance.date >= start, StudentAttendance.date <= end)
        .order_by(StudentAttendance.date))]
    holidays = [{"title": e.title, "start_date": e.start_date, "end_date": e.end_date}
                for e in ctx.db.scalars(select(CalendarEvent).where(
                    CalendarEvent.campus_id == ctx.campus_id, CalendarEvent.is_holiday.is_(True),
                    CalendarEvent.start_date <= end, CalendarEvent.end_date >= start))]
    sess = _session(ctx)
    year = _attendance_counts(ctx, st.id, sess.start_date, min(today, sess.end_date)) if sess else None
    return {"month": f"{y:04d}-{m:02d}", "days": days, "holidays": holidays,
            "summary": _attendance_counts(ctx, st.id, start, end), "session": year}


# ---------------------------------------------------------------- fees
@router.get("/children/{student_id}/fees")
def fees(student_id: int, ctx: Ctx = Depends(require("portal.view"))):
    st = _child(ctx, student_id)
    invoices = list(ctx.db.scalars(select(FeeInvoice).where(
        FeeInvoice.student_id == st.id, FeeInvoice.status != "cancelled")
        .order_by(FeeInvoice.due_date.desc(), FeeInvoice.id.desc()).limit(36)))
    payments = list(ctx.db.scalars(select(FeePayment).where(
        FeePayment.student_id == st.id, FeePayment.status == "posted")
        .order_by(FeePayment.paid_on.desc(), FeePayment.id.desc()).limit(24)))
    due, due_date = _fee_due(ctx, st.id)
    today = date.today()
    return {
        "total_due": str(due), "next_due_date": due_date,
        "invoices": [{"id": i.id, "invoice_no": i.invoice_no, "period": i.period, "kind": i.kind,
                      "issue_date": i.issue_date, "due_date": i.due_date, "net_amount": str(i.net_amount),
                      "paid_amount": str(i.paid_amount), "balance": str(i.net_amount - i.paid_amount),
                      "fine_amount": str(i.fine_amount), "status": i.status,
                      "overdue": i.status in OPEN and i.due_date < today,
                      "items": [{"description": it.description, "amount": str(it.amount - it.discount)}
                                for it in i.items]}
                     for i in invoices],
        "payments": [{"id": p.id, "receipt_no": p.receipt_no, "amount": str(p.amount), "method": p.method,
                      "paid_on": p.paid_on} for p in payments],
    }


@router.get("/children/{student_id}/fees/{invoice_id}/voucher.pdf")
def voucher(student_id: int, invoice_id: int, ctx: Ctx = Depends(require("portal.view"))):
    from app.services.fee_pdf import voucher_pdf
    st = _child(ctx, student_id)
    inv = ctx.db.get(FeeInvoice, invoice_id)
    if inv is None or inv.student_id != st.id or inv.status == "cancelled":
        raise HTTPException(404, "Voucher not found")
    return _pdf(voucher_pdf(ctx, inv), f"voucher-{inv.invoice_no}.pdf")


@router.get("/children/{student_id}/fees/receipts/{payment_id}.pdf")
def receipt(student_id: int, payment_id: int, ctx: Ctx = Depends(require("portal.view"))):
    from app.services.fee_pdf import receipt_pdf
    st = _child(ctx, student_id)
    pay = ctx.db.get(FeePayment, payment_id)
    if pay is None or pay.student_id != st.id or pay.status != "posted":
        raise HTTPException(404, "Receipt not found")
    return _pdf(receipt_pdf(ctx, pay), f"receipt-{pay.receipt_no}.pdf")


# ---------------------------------------------------------------- results
@router.get("/children/{student_id}/results")
def results(student_id: int, ctx: Ctx = Depends(require("portal.view"))):
    from app.services.exams import student_history
    st = _child(ctx, student_id)
    rows = student_history(ctx.db, st.id, published_only=True)
    return list(reversed(rows))  # newest first


@router.get("/children/{student_id}/results/{exam_id}/report-card.pdf")
def report_card(student_id: int, exam_id: int, request: Request, ctx: Ctx = Depends(require("portal.view"))):
    from app.api.v1.exams import base_url, report_card_settings
    from app.services.document_pdf import result_cards_pdf
    st = _child(ctx, student_id)
    e = ctx.db.get(Exam, exam_id)
    if e is None or e.campus_id != ctx.campus_id or e.status != "published":
        raise HTTPException(404, "Result not found")
    r = ctx.db.scalar(select(ExamResult).where(ExamResult.exam_id == e.id, ExamResult.student_id == st.id))
    if r is None:
        raise HTTPException(404, "Result not found")
    return _pdf(result_cards_pdf(ctx.db, e, [r], report_card_settings(ctx), base_url(ctx, request)),
                f"report-card-{e.id}-{st.admission_no}.pdf")


# ---------------------------------------------------------------- homework & diary
@router.get("/children/{student_id}/homework")
def homework(student_id: int, days: int = Query(default=14, ge=1, le=120),
             ctx: Ctx = Depends(require("portal.view"))):
    st = _child(ctx, student_id)
    enr, sec = _placement(ctx, st)
    if sec is None:
        return []
    since = date.today() - timedelta(days=days)
    rows = list(ctx.db.scalars(select(Homework).where(
        Homework.section_id == sec.id, Homework.session_id == enr.session_id,
        or_(Homework.assigned_on >= since, Homework.due_date >= date.today()))
        .order_by(Homework.assigned_on.desc(), Homework.id.desc()).limit(200)))
    subjects = dict(ctx.db.execute(select(Subject.id, Subject.name)).all())
    teachers = dict(ctx.db.execute(select(Employee.id, Employee.full_name)).all())
    subs = dict(ctx.db.execute(select(HomeworkSubmission.homework_id, HomeworkSubmission.status).where(
        HomeworkSubmission.student_id == st.id, HomeworkSubmission.homework_id.in_([h.id for h in rows] or [-1]))).all())
    return [{"id": h.id, "kind": h.kind, "title": h.title, "details": h.details, "language": h.language,
             "subject": subjects.get(h.subject_id), "teacher": teachers.get(h.employee_id),
             "assigned_on": h.assigned_on, "due_date": h.due_date, "requires_submission": h.requires_submission,
             "submission": subs.get(h.id),
             "attachments": [{"id": a.id, "name": a.original_name, "size": a.size_bytes} for a in h.attachments]}
            for h in rows]


@router.get("/children/{student_id}/homework/attachments/{attachment_id}")
def homework_attachment(student_id: int, attachment_id: int, ctx: Ctx = Depends(require("portal.view"))):
    st = _child(ctx, student_id)
    a = ctx.db.get(HomeworkAttachment, attachment_id)
    hw = ctx.db.get(Homework, a.homework_id) if a else None
    enrolled = hw is not None and ctx.db.scalar(select(Enrollment.id).where(
        Enrollment.student_id == st.id, Enrollment.section_id == hw.section_id,
        Enrollment.session_id == hw.session_id))
    if not enrolled:
        raise HTTPException(404, "Attachment not found")
    path = get_settings().upload_dir / a.file_path
    if not path.is_file():
        raise HTTPException(404, "Attachment file missing")
    return FileResponse(path, media_type=a.mime_type, filename=a.original_name)


# ---------------------------------------------------------------- timetable, transport, library
@router.get("/children/{student_id}/timetable")
def timetable(student_id: int, ctx: Ctx = Depends(require("portal.view"))):
    st = _child(ctx, student_id)
    enr, sec = _placement(ctx, st)
    if sec is None:
        return {"periods": [], "entries": []}
    periods = list(ctx.db.scalars(select(BellPeriod).where(BellPeriod.campus_id == ctx.campus_id)
                                  .order_by(BellPeriod.seq)))
    subjects = dict(ctx.db.execute(select(Subject.id, Subject.name)).all())
    teachers = dict(ctx.db.execute(select(Employee.id, Employee.full_name)).all())
    entries = ctx.db.scalars(select(TimetableEntry).where(
        TimetableEntry.section_id == sec.id, TimetableEntry.session_id == enr.session_id))
    return {"periods": [{"id": p.id, "label": p.label, "kind": p.kind, "start_time": p.start_time,
                         "end_time": p.end_time} for p in periods],
            "entries": [{"weekday": e.weekday, "period_id": e.period_id, "subject": subjects.get(e.subject_id),
                         "teacher": teachers.get(e.employee_id)} for e in entries]}


@router.get("/children/{student_id}/transport")
def transport(student_id: int, ctx: Ctx = Depends(require("portal.view"))):
    st = _child(ctx, student_id)
    a = ctx.db.scalar(select(TransportAssignment).where(
        TransportAssignment.student_id == st.id, TransportAssignment.status == "active"))
    if a is None:
        return None
    r, s = a.route, a.stop
    v = ctx.db.get(Vehicle, r.vehicle_id) if r.vehicle_id else None
    return {"route": r.name, "stop": s.name if s else None,
            "pickup_time": (s.pickup_time if s else None) or r.morning_departure,
            "drop_time": (s.drop_time if s else None) or r.afternoon_departure,
            "pickup": a.pickup, "drop": a.drop, "monthly_fee": str(a.monthly_fee),
            "vehicle": v.reg_no if v else None, "driver_name": v.driver_name if v else None,
            "driver_phone": v.driver_phone if v else None}


@router.get("/children/{student_id}/library")
def library(student_id: int, ctx: Ctx = Depends(require("portal.view"))):
    st = _child(ctx, student_id)
    loans = ctx.db.scalars(select(LibraryLoan).where(
        LibraryLoan.student_id == st.id, LibraryLoan.status == "issued").order_by(LibraryLoan.due_date))
    today = date.today()
    out = []
    for ln in loans:
        copy = ctx.db.get(BookCopy, ln.copy_id)
        out.append({"title": copy.book.title if copy else None, "author": copy.book.author if copy else None,
                    "issued_on": ln.issued_on, "due_date": ln.due_date, "overdue": ln.due_date < today})
    return out


@router.get("/calendar")
def calendar(days: int = Query(default=60, ge=1, le=366), ctx: Ctx = Depends(require("portal.view"))):
    today = date.today()
    rows = ctx.db.scalars(select(CalendarEvent).where(
        CalendarEvent.campus_id == ctx.campus_id, CalendarEvent.end_date >= today,
        CalendarEvent.start_date <= today + timedelta(days=days)).order_by(CalendarEvent.start_date))
    return [{"title": e.title, "title_ur": e.title_ur, "event_type": e.event_type, "start_date": e.start_date,
             "end_date": e.end_date, "is_holiday": e.is_holiday, "is_tentative": e.is_tentative,
             "description": e.description} for e in rows]


# ---------------------------------------------------------------- staff: parent sign-ins
class AccountIn(BaseModel):
    username: str | None = Field(default=None, min_length=3, max_length=60, pattern=r"^[A-Za-z0-9._-]+$")


def _guardian(ctx: Ctx, guardian_id: int) -> Guardian:
    g = ctx.db.get(Guardian, guardian_id)
    if g is None or g.campus_id != ctx.campus_id:
        raise HTTPException(404, "Guardian not found")
    return g


def _temp_password() -> str:
    # easy to read out over the phone: no 0/O, 1/l/I
    alphabet = "abcdefghjkmnpqrstuvwxyz"
    return (secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") + "".join(secrets.choice(alphabet) for _ in range(5))
            + "".join(secrets.choice("23456789") for _ in range(3)))


def _default_username(ctx: Ctx, g: Guardian) -> str:
    digits = re.sub(r"\D", "", g.phone or "")
    base = f"p{digits[-10:]}" if len(digits) >= 7 else "parent" + str(g.id)
    name, n = base, 1
    while ctx.db.scalar(select(User.id).where(User.username == name)):
        n += 1
        name = f"{base}-{n}"
    return name


def _account_out(ctx: Ctx, g: Guardian) -> dict:
    u = ctx.db.get(User, g.user_id) if g.user_id else None
    children = ctx.db.scalars(select(Student).join(StudentGuardian, StudentGuardian.student_id == Student.id)
                              .where(StudentGuardian.guardian_id == g.id, Student.deleted_at.is_(None)))
    return {"guardian_id": g.id, "guardian": g.full_name, "phone": g.phone,
            "children": [c.full_name for c in children],
            "account": None if u is None else {"user_id": u.id, "username": u.username, "is_active": u.is_active,
                                                "last_login_at": u.last_login_at,
                                                "must_change_password": u.must_change_password}}


@accounts.get("/{guardian_id}")
def account(guardian_id: int, ctx: Ctx = Depends(require("users.view"))):
    return _account_out(ctx, _guardian(ctx, guardian_id))


@accounts.post("/{guardian_id}", status_code=201)
def create_account(guardian_id: int, body: AccountIn, ctx: Ctx = Depends(require("users.create"))):
    """Give a guardian a parent sign-in (or a new temporary password if they already have one)."""
    g = _guardian(ctx, guardian_id)
    temp = _temp_password()
    u = ctx.db.get(User, g.user_id) if g.user_id else None
    if u is not None and not ({r.code for r in u.roles} <= {"parent"}):
        raise HTTPException(409, "This guardian's sign-in is a staff account; manage it under Users.")
    if u is None:
        role = ctx.db.scalar(select(Role).where(Role.code == "parent"))
        if role is None:
            raise HTTPException(500, "The parent role is missing")
        username = (body.username or _default_username(ctx, g)).lower()
        u = User(username=username, full_name=g.full_name, phone=g.phone, email=None, campus_id=ctx.campus_id,
                 password_hash=hash_password(temp), must_change_password=True, roles=[role])
        ctx.db.add(u)
        try:
            ctx.db.flush()
        except IntegrityError:
            ctx.db.rollback()
            raise HTTPException(409, "That username is already taken") from None
        g.user_id = u.id
        audit_ctx(ctx, "create", "user", u.id, f"Created parent sign-in {u.username} for {g.full_name}")
    else:
        u.password_hash = hash_password(temp)
        u.must_change_password = True
        u.is_active = True
        u.failed_login_count = 0
        u.locked_until = None
        u.token_version += 1
        ctx.db.execute(update(RefreshToken).where(RefreshToken.user_id == u.id, RefreshToken.revoked_at.is_(None))
                       .values(revoked_at=datetime.now(UTC)))
        audit_ctx(ctx, "update", "user", u.id, f"Reset parent sign-in {u.username} for {g.full_name}",
                  {"password": ["***", "reset"]})
    ctx.db.commit()
    out = _account_out(ctx, g)
    out["temporary_password"] = temp  # shown once, to give to the parent
    return out


@accounts.delete("/{guardian_id}", status_code=204)
def disable_account(guardian_id: int, ctx: Ctx = Depends(require("users.edit"))):
    g = _guardian(ctx, guardian_id)
    u = ctx.db.get(User, g.user_id) if g.user_id else None
    if u is None:
        raise HTTPException(404, "This guardian has no sign-in")
    if not ({r.code for r in u.roles} <= {"parent"}):
        raise HTTPException(409, "This guardian's sign-in is a staff account; manage it under Users.")
    u.is_active = False
    u.token_version += 1
    audit_ctx(ctx, "update", "user", u.id, f"Disabled parent sign-in {u.username}")
    ctx.db.commit()
