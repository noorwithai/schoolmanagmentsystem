"""Library rules: loan limits, due dates, renewals, late / lost / damaged fines, fine payment
(posted to accounts once, source ``library_fine``) and overdue reminders to parents."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models import Employee, SchoolProfile, Section, Student
from app.models.library import (
    DEFAULT_LIBRARY_CATEGORIES,
    DEFAULT_LIBRARY_SETTINGS,
    BookCategory,
    BookCopy,
    LibraryFine,
    LibraryLoan,
)
from app.services import finance, messaging
from app.services.common import next_number
from app.services.fees import q
from app.services.students import active_enrollment

ZERO = Decimal("0.00")


# ---------------------------------------------------------------- settings & defaults
def ensure_defaults(db, campus_id: int) -> None:
    if db.scalar(select(BookCategory.id).where(BookCategory.campus_id == campus_id).limit(1)) is None:
        db.add_all(BookCategory(campus_id=campus_id, name=n) for n in DEFAULT_LIBRARY_CATEGORIES)
        db.flush()


def settings(db, campus_id: int) -> dict:
    p = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id))
    saved = ((p.extra or {}).get("library") or {}) if p else {}
    return {**DEFAULT_LIBRARY_SETTINGS, **{k: v for k, v in saved.items() if k in DEFAULT_LIBRARY_SETTINGS}}


def save_settings(db, campus_id: int, values: dict) -> dict:
    p = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id))
    clean = {k: (str(v) if isinstance(v, Decimal) else v) for k, v in values.items() if k in DEFAULT_LIBRARY_SETTINGS}
    p.extra = {**(p.extra or {}), "library": clean}
    return settings(db, campus_id)


def next_accession(db, campus_id: int) -> str:
    while True:
        acc = f"{next_number(db, campus_id, 'library:accession'):05d}"
        if db.scalar(select(BookCopy.id).where(BookCopy.campus_id == campus_id,
                                               BookCopy.accession_no == acc)) is None:
            return acc


# ---------------------------------------------------------------- borrowers
def borrower(db, campus_id: int, student_id: int | None, employee_id: int | None) -> tuple[str, Student | Employee]:
    if (student_id is None) == (employee_id is None):
        raise HTTPException(422, "Choose either a student or a staff member")
    if student_id:
        st = db.get(Student, student_id)
        if st is None or st.campus_id != campus_id or st.deleted_at:
            raise HTTPException(404, "Student not found")
        return "student", st
    e = db.get(Employee, employee_id)
    if e is None or e.campus_id != campus_id or e.deleted_at:
        raise HTTPException(404, "Staff member not found")
    return "employee", e


def borrower_label(db, loan: LibraryLoan) -> dict:
    if loan.student_id:
        st = db.get(Student, loan.student_id)
        enr = active_enrollment(st)
        sec = db.get(Section, enr.section_id) if enr else None
        return {"type": "student", "id": st.id, "name": st.full_name, "number": st.admission_no,
                "detail": sec.label if sec else st.status}
    e = db.get(Employee, loan.employee_id)
    return {"type": "employee", "id": e.id, "name": e.full_name, "number": e.employee_no, "detail": e.designation}


def _borrower_filter(stmt, model, student_id: int | None, employee_id: int | None):
    return stmt.where(model.student_id == student_id) if student_id else stmt.where(model.employee_id == employee_id)


def open_loans(db, campus_id: int, student_id: int | None, employee_id: int | None) -> list[LibraryLoan]:
    stmt = select(LibraryLoan).where(LibraryLoan.campus_id == campus_id, LibraryLoan.status == "issued")
    return list(db.scalars(_borrower_filter(stmt, LibraryLoan, student_id, employee_id).order_by(LibraryLoan.due_date)))


def unpaid_fines(db, campus_id: int, student_id: int | None, employee_id: int | None) -> Decimal:
    stmt = (select(func.coalesce(func.sum(LibraryFine.amount), 0)).join(LibraryLoan, LibraryLoan.id == LibraryFine.loan_id)
            .where(LibraryFine.campus_id == campus_id, LibraryFine.status == "unpaid"))
    return q(db.scalar(_borrower_filter(stmt, LibraryLoan, student_id, employee_id)) or 0)


# ---------------------------------------------------------------- fines
def late_fine(cfg: dict, due: date, returned: date) -> tuple[int, Decimal]:
    days = (returned - due).days - int(cfg["grace_days"] or 0)
    if days <= 0:
        return 0, ZERO
    amount = q(Decimal(str(cfg["fine_per_day"])) * days)
    cap = Decimal(str(cfg["max_fine"] or 0))
    return days, (min(amount, q(cap)) if cap > 0 else amount)


def _add_fine(db, loan: LibraryLoan, kind: str, amount: Decimal, days: int, user_id: int | None,
              notes: str | None = None) -> LibraryFine | None:
    amount = q(amount)
    if amount <= 0:
        return None
    on = date.today()
    f = LibraryFine(campus_id=loan.campus_id, loan_id=loan.id, kind=kind, days=days, amount=amount,
                    status="unpaid", created_by_id=user_id, notes=notes,
                    fine_no=f"LF-{on.year}-{next_number(db, loan.campus_id, f'library:fine:{on.year}'):05d}")
    db.add(f)
    db.flush()
    return f


def _lock(db, model, obj_id: int):
    return db.scalar(select(model).where(model.id == obj_id).with_for_update())


# ---------------------------------------------------------------- circulation
def issue(db, *, campus_id: int, copy: BookCopy, student_id: int | None, employee_id: int | None,
          issued_on: date, due_date: date | None, user_id: int | None, override: bool = False) -> LibraryLoan:
    kind, who = borrower(db, campus_id, student_id, employee_id)
    if (kind == "student" and who.status != "active") or (kind == "employee" and who.status != "active"):
        raise HTTPException(422, f"{who.full_name} is not active and cannot borrow books")
    copy = _lock(db, BookCopy, copy.id)
    if copy.status != "available":
        raise HTTPException(409, f"Copy {copy.accession_no} is {copy.status}, not available")
    if not copy.book.is_active:
        raise HTTPException(422, "This title is withdrawn from the catalogue")
    cfg = settings(db, campus_id)
    loans = open_loans(db, campus_id, student_id, employee_id)
    limit = int(cfg[f"max_books_{kind}"])
    if len(loans) >= limit:
        raise HTTPException(409, f"{who.full_name} already has {len(loans)} book(s); the limit is {limit}")
    if not override:
        if cfg["block_when_overdue"] and any(l.due_date < issued_on for l in loans):
            raise HTTPException(409, f"{who.full_name} has an overdue book; return it first")
        owed = unpaid_fines(db, campus_id, student_id, employee_id)
        if cfg["block_unpaid_fines"] and owed > 0:
            raise HTTPException(409, f"{who.full_name} has unpaid library fines of {owed}")
    due = due_date or issued_on + timedelta(days=int(cfg[f"loan_days_{kind}"]))
    if due < issued_on:
        raise HTTPException(422, "The due date cannot be before the issue date")
    loan = LibraryLoan(campus_id=campus_id, copy_id=copy.id, student_id=student_id, employee_id=employee_id,
                       issued_on=issued_on, due_date=due, status="issued", renewals=0, issued_by_id=user_id)
    copy.status = "issued"
    db.add(loan)
    db.flush()
    return loan


def _open_loan(db, loan: LibraryLoan) -> LibraryLoan:
    loan = _lock(db, LibraryLoan, loan.id)
    if loan.status != "issued":
        raise HTTPException(409, f"This loan is already {loan.status}")
    return loan


def return_loan(db, loan: LibraryLoan, *, returned_on: date, condition: str, damaged: bool,
                damage_fine: Decimal, remarks: str | None, user_id: int | None) -> list[LibraryFine]:
    loan = _open_loan(db, loan)
    if returned_on < loan.issued_on:
        raise HTTPException(422, "The return date is before the issue date")
    fines = []
    days, amt = late_fine(settings(db, loan.campus_id), loan.due_date, returned_on)
    if f := _add_fine(db, loan, "late", amt, days, user_id, f"{days} day(s) late"):
        fines.append(f)
    if damaged and (f := _add_fine(db, loan, "damaged", damage_fine, 0, user_id, remarks)):
        fines.append(f)
    loan.status, loan.returned_on, loan.return_condition = "returned", returned_on, condition
    loan.returned_to_id, loan.remarks = user_id, remarks
    copy = _lock(db, BookCopy, loan.copy_id)
    copy.condition = condition
    copy.status = "damaged" if damaged else "available"
    db.flush()
    return fines


def renew(db, loan: LibraryLoan, on: date) -> LibraryLoan:
    loan = _open_loan(db, loan)
    cfg = settings(db, loan.campus_id)
    if loan.renewals >= int(cfg["max_renewals"]):
        raise HTTPException(409, f"Already renewed {loan.renewals} time(s); the limit is {cfg['max_renewals']}")
    if on > loan.due_date:
        raise HTTPException(409, "An overdue book must be returned (and any fine settled) before it is issued again")
    kind = "student" if loan.student_id else "employee"
    loan.due_date = max(loan.due_date, on) + timedelta(days=int(cfg[f"loan_days_{kind}"]))
    loan.renewals += 1
    db.flush()
    return loan


def mark_lost(db, loan: LibraryLoan, *, on: date, amount: Decimal | None, remarks: str | None,
              user_id: int | None) -> list[LibraryFine]:
    loan = _open_loan(db, loan)
    copy = _lock(db, BookCopy, loan.copy_id)
    price = amount if amount is not None else (copy.book.price or ZERO)
    fines = []
    days, late = late_fine(settings(db, loan.campus_id), loan.due_date, max(on, loan.issued_on))
    if f := _add_fine(db, loan, "late", late, days, user_id, f"{days} day(s) late before being reported lost"):
        fines.append(f)
    if f := _add_fine(db, loan, "lost", price, 0, user_id, remarks or "Replacement cost of a lost book"):
        fines.append(f)
    loan.status, loan.returned_on, loan.remarks, loan.returned_to_id = "lost", max(on, loan.issued_on), remarks, user_id
    copy.status = "lost"
    db.flush()
    return fines


def pay_fine(db, fine: LibraryFine, *, method: str, paid_on: date, user_id: int | None) -> LibraryFine:
    fine = _lock(db, LibraryFine, fine.id)
    if fine.status != "unpaid":
        raise HTTPException(409, f"Fine {fine.fine_no} is already {fine.status}")
    acct = finance.account_for_method(db, fine.campus_id, method)
    who = borrower_label(db, fine.loan)
    finance.post_system(db, campus_id=fine.campus_id, source_type="library_fine", source_id=fine.id,
                        entry_date=paid_on, kind="income", account_id=acct.id,
                        category_id=finance.category(db, fine.campus_id, "LIBRARY_FINE").id,
                        amount_in=fine.amount, party=f"{who['name']} ({who['number']})", method=method,
                        reference=fine.fine_no, description=f"Library fine {fine.fine_no} ({fine.kind})",
                        user_id=user_id)
    fine.status, fine.paid_on, fine.method, fine.account_id = "paid", paid_on, method, acct.id
    fine.decided_by_id, fine.decided_at = user_id, datetime.now(UTC)
    db.flush()
    return fine


def waive_fine(db, fine: LibraryFine, *, reason: str, user_id: int | None) -> LibraryFine:
    fine = _lock(db, LibraryFine, fine.id)
    if fine.status != "unpaid":
        raise HTTPException(409, f"Fine {fine.fine_no} is already {fine.status}")
    fine.status, fine.waived_reason = "waived", reason
    fine.decided_by_id, fine.decided_at = user_id, datetime.now(UTC)
    db.flush()
    return fine


# ---------------------------------------------------------------- reminders
def send_overdue_reminders(db, campus_id: int, today: date, user_id: int | None, school_name: str) -> int:
    """One message per overdue student loan per day (parents get it by SMS/WhatsApp per consent)."""
    loans = db.scalars(select(LibraryLoan).where(LibraryLoan.campus_id == campus_id, LibraryLoan.status == "issued",
                                                 LibraryLoan.student_id.is_not(None),
                                                 LibraryLoan.due_date < today)).all()
    cfg = settings(db, campus_id)
    n = 0
    for loan in loans:
        st = db.get(Student, loan.student_id)
        if st.status != "active":
            continue
        _, fine = late_fine(cfg, loan.due_date, today)
        n += messaging.queue_for_student_guardians(
            db, st, "library_overdue",
            {"student_name": st.full_name, "book_title": loan.copy.book.title, "due_date": f"{loan.due_date:%d-%m-%Y}",
             "days": (today - loan.due_date).days, "fine": f"{fine:,.0f}", "school_name": school_name},
            dedupe=f"library:{loan.id}:{today.isoformat()}", user_id=user_id,
            related_type="library_loan", related_id=loan.id)
        loan.last_reminder_on = today
    db.flush()
    return n
