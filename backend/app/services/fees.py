"""Fee engine. All functions run inside the caller's transaction; callers commit.

Invariant (tested): for every student
    ledger balance == sum(open invoice balances) - unallocated advance credit
"""
from __future__ import annotations

import calendar
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import (
    AcademicSession,
    Enrollment,
    FeeCategory,
    FeeHead,
    FeeInstallment,
    FeeInvoice,
    FeeInvoiceItem,
    FeePayment,
    FeePaymentAllocation,
    FeeRefund,
    FeeStructure,
    SchoolProfile,
    Section,
    Student,
    StudentFeeOverride,
    StudentLedgerEntry,
)
from app.models.base import ZERO
from app.services.common import next_number
from app.services.students import siblings

CENT = Decimal("0.01")
REFERENCE_REQUIRED = {"bank", "easypaisa", "jazzcash", "cheque", "online"}


def q(v: Decimal | int | float | str) -> Decimal:
    return Decimal(str(v)).quantize(CENT, rounding=ROUND_HALF_UP)


def _profile(db, campus_id: int) -> SchoolProfile:
    p = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id))
    return p or SchoolProfile(campus_id=campus_id)


def ledger(db, *, campus_id: int, student_id: int, entry_type: str, description: str,
           debit: Decimal = ZERO, credit: Decimal = ZERO, invoice_id: int | None = None,
           payment_id: int | None = None, user_id: int | None = None, on: date | None = None) -> None:
    db.add(StudentLedgerEntry(campus_id=campus_id, student_id=student_id, entry_type=entry_type,
                              description=description[:200], debit=q(debit), credit=q(credit),
                              invoice_id=invoice_id, payment_id=payment_id, created_by_id=user_id,
                              entry_date=on or date.today()))


def ledger_balance(db, student_id: int) -> Decimal:
    d, c = db.execute(select(func.coalesce(func.sum(StudentLedgerEntry.debit), 0),
                             func.coalesce(func.sum(StudentLedgerEntry.credit), 0))
                      .where(StudentLedgerEntry.student_id == student_id)).one()
    return q(Decimal(str(d)) - Decimal(str(c)))


def payment_unallocated(db, payment: FeePayment) -> Decimal:
    if payment.status != "posted":
        return ZERO
    used = db.scalar(select(func.coalesce(func.sum(FeePaymentAllocation.amount), 0))
                     .where(FeePaymentAllocation.payment_id == payment.id))
    return q(payment.amount - Decimal(str(used)))


def student_credit(db, student_id: int) -> Decimal:
    total = ZERO
    for p in db.scalars(select(FeePayment).where(FeePayment.student_id == student_id,
                                                 FeePayment.status == "posted")):
        total += payment_unallocated(db, p)
    return q(total)


def refresh_status(inv: FeeInvoice) -> None:
    if inv.status == "cancelled":
        return
    due = q(inv.net_amount + inv.fine_amount)
    if inv.paid_amount <= 0:
        inv.status = "unpaid" if due > 0 else "paid"
    elif inv.paid_amount >= due:
        inv.status = "paid"
    else:
        inv.status = "partial"


def lock_student_account(db, student_id: int) -> None:
    """Serialise every change to one student's fee account (payments, reversals, vouchers,
    fines, waivers). Row lock on PostgreSQL, held until commit; SQLite already allows only
    one writer at a time. Callers touching several students lock them in ascending id order,
    which keeps lock ordering consistent and deadlock-free."""
    db.execute(select(Student.id).where(Student.id == student_id).with_for_update())


def open_invoices(db, student_id: int) -> list[FeeInvoice]:
    return list(db.scalars(select(FeeInvoice).where(
        FeeInvoice.student_id == student_id, FeeInvoice.status.in_(("unpaid", "partial")))
        .order_by(FeeInvoice.due_date, FeeInvoice.id)
        .execution_options(populate_existing=True)))


def allocate(db, payment: FeePayment, invoices: list[FeeInvoice], amount: Decimal) -> Decimal:
    """Allocate up to `amount` of payment to invoices in order; returns amount left."""
    left = q(amount)
    for inv in invoices:
        if left <= 0:
            break
        bal = inv.balance
        if bal <= 0:
            continue
        part = min(bal, left)
        db.add(FeePaymentAllocation(payment_id=payment.id, invoice_id=inv.id, amount=part))
        inv.paid_amount = q(inv.paid_amount + part)
        refresh_status(inv)
        refresh_installment_due_date(db, inv)
        left = q(left - part)
    db.flush()
    return left


def apply_advance_credit(db, student_id: int) -> None:
    """Use any unallocated (advance) payments against open invoices, oldest first."""
    invs = open_invoices(db, student_id)
    if not invs:
        return
    for p in db.scalars(select(FeePayment).where(FeePayment.student_id == student_id,
                                                 FeePayment.status == "posted")
                        .order_by(FeePayment.id)):
        rem = payment_unallocated(db, p)
        if rem > 0:
            allocate(db, p, invs, rem)


# ---------------------------------------------------------------- invoice generation
def discount_percent_for(db, student: Student) -> Decimal:
    pct = Decimal(student.discount_percent or 0)
    if student.fee_category_id:
        fc = db.get(FeeCategory, student.fee_category_id)
        if fc:
            pct = max(pct, Decimal(fc.discount_percent))
    sib_pct = Decimal(_profile(db, student.campus_id).sibling_discount_percent or 0)
    if sib_pct > 0:
        sibs = [s for s in siblings(db, student) if s.status == "active"]
        # eldest-admitted child pays full; younger siblings get the discount
        if sibs and any(s.id < student.id for s in sibs):
            pct += sib_pct
    return min(pct, Decimal(100))


def _amounts_for(db, student: Student, session_id: int, class_id: int,
                 heads: set[int] | None, frequencies: set[str],
                 period: str | None = None) -> list[tuple[FeeHead, Decimal]]:
    """Fee lines for one student. Precedence per head: the student's individual override, then
    (TRANSPORT head only, for a monthly period) the student's transport route fee, then the
    class fee structure."""
    from app.services import transport  # local import: transport imports this module

    overrides = {o.fee_head_id: o.amount for o in db.scalars(select(StudentFeeOverride).where(
        StudentFeeOverride.student_id == student.id, StudentFeeOverride.session_id == session_id))}
    amounts: dict[int, tuple[FeeHead, Decimal]] = {}
    for fs in db.scalars(select(FeeStructure).where(FeeStructure.session_id == session_id,
                                                    FeeStructure.class_id == class_id)):
        amounts[fs.fee_head_id] = (fs.fee_head, fs.amount)
    if period:
        route_fee = transport.monthly_fee_for(db, student.id, period)
        head = transport.fee_head(db, student.campus_id) if route_fee is not None else None
        if head is not None:
            amounts[head.id] = (head, route_fee)
    out = []
    for head_id, (head, base) in amounts.items():
        if not head.is_active:
            continue
        if heads is not None:
            if head.id not in heads:
                continue
        elif head.frequency not in frequencies:
            continue
        amt = q(overrides.get(head.id, base))
        if amt > 0:
            out.append((head, amt))
    return sorted(out, key=lambda x: x[0].id)


LATE_ISSUE_DAYS = 7  # due date given to vouchers issued after the school's due day


def generate_invoices(db, *, campus_id: int, session: AcademicSession, period: str,
                      kind: str = "monthly", section_ids: list[int] | None = None,
                      student_ids: list[int] | None = None, fee_head_ids: list[int] | None = None,
                      issue_date: date | None = None, due_date: date | None = None,
                      user_id: int | None = None) -> dict:
    year, month = map(int, period.split("-"))
    profile = _profile(db, campus_id)
    issue_date = issue_date or date.today()
    if due_date is None:
        due_day = min(profile.fee_due_day or 10, calendar.monthrange(year, month)[1])
        due_date = date(year, month, due_day)
        if due_date < issue_date:  # made after the month's due day (say on the 20th): a week to pay
            due_date = issue_date + timedelta(days=LATE_ISSUE_DAYS)
    if due_date < issue_date:
        raise HTTPException(422, "Due date cannot be before the issue date")
    stmt = (select(Student, Enrollment).join(Enrollment, Enrollment.student_id == Student.id)
            .where(Student.campus_id == campus_id, Student.deleted_at.is_(None),
                   Student.status == "active", Enrollment.status == "active",
                   Enrollment.session_id == session.id))
    if section_ids:
        stmt = stmt.where(Enrollment.section_id.in_(section_ids))
    if student_ids:
        stmt = stmt.where(Student.id.in_(student_ids))
    heads = set(fee_head_ids) if fee_head_ids else None
    created, skipped, empty, total = [], 0, 0, ZERO
    for st, enr in db.execute(stmt.order_by(Student.id)).all():
        lock_student_account(db, st.id)
        exists = db.scalar(select(FeeInvoice.id).where(FeeInvoice.student_id == st.id,
                                                       FeeInvoice.period == period,
                                                       FeeInvoice.kind == kind))
        if exists:
            skipped += 1
            continue
        section = db.get(Section, enr.section_id)
        lines = _amounts_for(db, st, session.id, section.class_id, heads, {"monthly"}, period)
        if not lines:
            empty += 1
            continue
        pct = discount_percent_for(db, st)
        inv = FeeInvoice(campus_id=campus_id, student_id=st.id, session_id=session.id,
                         section_id=section.id, period=period, kind=kind, issue_date=issue_date,
                         due_date=due_date, created_by_id=user_id, fine_amount=ZERO,
                         paid_amount=ZERO, status="unpaid",
                         invoice_no=f"INV-{year}{month:02d}-{next_number(db, campus_id, f'invoice:{period}'):05d}")
        gross = disc = ZERO
        for head, amt in lines:
            d = q(amt * pct / 100) if head.discount_applicable else ZERO
            inv.items.append(FeeInvoiceItem(fee_head_id=head.id, description=head.name,
                                            amount=amt, discount=d))
            gross += amt
            disc += d
        inv.gross_amount, inv.discount_amount = q(gross), q(disc)
        inv.net_amount = q(gross - disc)
        refresh_status(inv)
        db.add(inv)
        db.flush()
        ledger(db, campus_id=campus_id, student_id=st.id, entry_type="invoice",
               description=f"Fee voucher {inv.invoice_no} ({period})", debit=inv.net_amount,
               invoice_id=inv.id, user_id=user_id, on=issue_date)
        apply_advance_credit(db, st.id)
        created.append(inv.id)
        total += inv.net_amount
    return {"created": len(created), "skipped_existing": skipped, "no_fee_structure": empty,
            "total_amount": str(q(total)), "invoice_ids": created}


# ---------------------------------------------------------------- payments
def existing_for_key(db, idempotency_key: str, student_id: int, amount: Decimal) -> FeePayment | None:
    existing = db.scalar(select(FeePayment).where(FeePayment.idempotency_key == idempotency_key))
    if existing and (existing.student_id != student_id or existing.amount != q(amount)):
        raise HTTPException(409, "Idempotency key already used for a different payment")
    return existing


def _check_reference_unused(db, campus_id: int, method: str, reference: str | None) -> None:
    if method == "cash" or not reference:
        return
    dup = db.scalar(select(FeePayment).where(FeePayment.campus_id == campus_id,
                                             FeePayment.method == method,
                                             FeePayment.reference == reference,
                                             FeePayment.status == "posted"))
    if dup:
        raise HTTPException(409, f"Reference {reference} was already recorded on receipt {dup.receipt_no}")


def record_payment(db, *, campus_id: int, student: Student, amount: Decimal, method: str,
                   paid_on: date, idempotency_key: str, reference: str | None = None,
                   invoice_ids: list[int] | None = None, remarks: str | None = None,
                   user_id: int | None = None) -> tuple[FeePayment, bool]:
    """Returns (payment, created). Re-sending the same idempotency key returns the
    original payment without posting it twice â€” also when the copies arrive concurrently."""
    amount = q(amount)
    if amount <= 0:
        raise HTTPException(422, "Amount must be greater than zero")
    if paid_on > date.today():
        raise HTTPException(422, "Payment date cannot be in the future")
    reference = reference.strip() if reference and reference.strip() else None
    if method in REFERENCE_REQUIRED and not reference:
        raise HTTPException(422, f"A transaction reference is required for {method} payments")
    lock_student_account(db, student.id)
    existing = existing_for_key(db, idempotency_key, student.id, amount)
    if existing:
        return existing, False
    _check_reference_unused(db, campus_id, method, reference)
    year = paid_on.year
    pay = FeePayment(campus_id=campus_id, student_id=student.id, amount=amount, method=method,
                     reference=reference, paid_on=paid_on,
                     received_by_id=user_id, idempotency_key=idempotency_key, remarks=remarks,
                     receipt_no=f"RCP-{year}-{next_number(db, campus_id, f'receipt:{year}'):06d}")
    try:
        with db.begin_nested():  # savepoint: a unique-rule clash leaves the transaction usable
            db.add(pay)
            db.flush()
    except IntegrityError:
        # Another cashier committed the same key or reference a moment earlier.
        existing = existing_for_key(db, idempotency_key, student.id, amount)
        if existing:
            return existing, False
        _check_reference_unused(db, campus_id, method, reference)
        raise
    invs = open_invoices(db, student.id)
    if invoice_ids:
        chosen = [i for i in invs if i.id in set(invoice_ids)]
        if len(chosen) != len(set(invoice_ids)):
            raise HTTPException(422, "One or more selected vouchers are not open for this student")
        invs = chosen + [i for i in invs if i.id not in set(invoice_ids)]
    allocate(db, pay, invs, amount)
    ledger(db, campus_id=campus_id, student_id=student.id, entry_type="payment",
           description=f"Payment {pay.receipt_no} ({method})", credit=amount, payment_id=pay.id,
           user_id=user_id, on=paid_on)
    from app.services import finance  # local import: finance depends on this module
    finance.on_fee_payment(db, pay, user_id)
    return pay, True


def _lock_and_refresh(db, obj) -> None:
    lock_student_account(db, obj.student_id)
    db.refresh(obj)  # re-read after the lock so we act on the latest committed values


def reverse_payment(db, payment: FeePayment, reason: str, user_id: int | None) -> None:
    _lock_and_refresh(db, payment)
    if payment.status != "posted":
        raise HTTPException(409, "Payment is already reversed")
    allocations = db.scalars(select(FeePaymentAllocation)
                             .where(FeePaymentAllocation.payment_id == payment.id)).all()
    if any(a.refund_id for a in allocations):
        raise HTTPException(409, "Part of this payment has already been refunded; "
                                 "it cannot be reversed")
    for a in allocations:
        inv = db.get(FeeInvoice, a.invoice_id, populate_existing=True)
        inv.paid_amount = q(inv.paid_amount - a.amount)
        if inv.status == "cancelled":
            continue
        refresh_status(inv)
    payment.status = "reversed"
    payment.reversed_at = datetime.now(UTC)
    payment.reversed_by_id = user_id
    payment.reversal_reason = reason
    ledger(db, campus_id=payment.campus_id, student_id=payment.student_id,
           entry_type="payment_reversal", description=f"Reversal of {payment.receipt_no}: {reason}",
           debit=payment.amount, payment_id=payment.id, user_id=user_id)
    db.flush()
    # Other advance payments may now cover the re-opened invoices.
    apply_advance_credit(db, payment.student_id)
    from app.services import finance
    finance.on_fee_payment_reversed(db, payment, reason, user_id)
    for a in allocations:
        refresh_installment_due_date(db, db.get(FeeInvoice, a.invoice_id))


# ---------------------------------------------------------------- refunds
def refund_credit(db, *, campus_id: int, student: Student, amount: Decimal, method: str,
                  refunded_on: date, reason: str, reference: str | None, idempotency_key: str,
                  user_id: int | None) -> tuple[FeeRefund, bool]:
    """Pay back advance (unallocated) credit. Consumes credit oldest payment first."""
    lock_student_account(db, student.id)
    existing = db.scalar(select(FeeRefund).where(FeeRefund.idempotency_key == idempotency_key))
    if existing:
        if existing.student_id != student.id or existing.amount != q(amount):
            raise HTTPException(409, "Idempotency key already used for a different refund")
        return existing, False
    amount = q(amount)
    if refunded_on > date.today():
        raise HTTPException(422, "Refund date cannot be in the future")
    if method in REFERENCE_REQUIRED and not (reference and reference.strip()):
        raise HTTPException(422, f"A transaction reference is required for {method} refunds")
    credit = student_credit(db, student.id)
    if amount > credit:
        raise HTTPException(422, f"Only {credit:,.2f} of advance credit is available to refund")
    refund = FeeRefund(campus_id=campus_id, student_id=student.id, amount=amount, method=method,
                       reference=(reference or "").strip() or None, refunded_on=refunded_on,
                       reason=reason, idempotency_key=idempotency_key, created_by_id=user_id,
                       refund_no=f"RFD-{refunded_on.year}-{next_number(db, campus_id, f'refund:{refunded_on.year}'):05d}")
    db.add(refund)
    db.flush()
    left = amount
    for p in db.scalars(select(FeePayment).where(FeePayment.student_id == student.id,
                                                 FeePayment.status == "posted").order_by(FeePayment.id)):
        if left <= 0:
            break
        part = min(payment_unallocated(db, p), left)
        if part > 0:
            db.add(FeePaymentAllocation(payment_id=p.id, refund_id=refund.id, amount=part))
            db.flush()
            left = q(left - part)
    ledger(db, campus_id=campus_id, student_id=student.id, entry_type="refund",
           description=f"Refund {refund.refund_no}: {reason}", debit=amount, user_id=user_id,
           on=refunded_on)
    from app.services import finance
    finance.on_fee_refund(db, refund, user_id)
    return refund, True


# ---------------------------------------------------------------- installments
def set_installments(db, inv: FeeInvoice, plan: list[tuple[date, Decimal]]) -> None:
    """Replace the installment plan of an open voucher. Amounts must add up to the voucher
    total (net + fine); dates must be increasing. An empty plan removes installments."""
    _lock_and_refresh(db, inv)
    if inv.status not in ("unpaid", "partial"):
        raise HTTPException(409, "Only open vouchers can be put on installments")
    old_dates = []
    for old in db.scalars(select(FeeInstallment).where(FeeInstallment.invoice_id == inv.id)):
        old_dates.append(old.due_date)
        db.delete(old)
    db.flush()
    if not plan:
        if old_dates:  # whole voucher due again from the earliest date the plan allowed
            inv.due_date = min(old_dates)
        return
    if len(plan) < 2:
        raise HTTPException(422, "An installment plan needs at least two installments")
    total = q(inv.net_amount + inv.fine_amount)
    if q(sum((a for _, a in plan), ZERO)) != total:
        raise HTTPException(422, f"Installments must add up to the voucher total of {total:,.2f}")
    dates = [d for d, _ in plan]
    if dates != sorted(dates) or len(set(dates)) != len(dates):
        raise HTTPException(422, "Installment dates must be different and in order")
    if dates[0] < inv.issue_date:
        raise HTTPException(422, "First installment cannot be due before the voucher was issued")
    for i, (d, a) in enumerate(plan, start=1):
        if a <= 0:
            raise HTTPException(422, "Every installment must be more than zero")
        db.add(FeeInstallment(invoice_id=inv.id, seq=i, due_date=d, amount=q(a)))
    db.flush()
    refresh_installment_due_date(db, inv)


def installments(db, invoice_id: int) -> list[FeeInstallment]:
    return list(db.scalars(select(FeeInstallment).where(FeeInstallment.invoice_id == invoice_id)
                           .order_by(FeeInstallment.seq)))


def refresh_installment_due_date(db, inv: FeeInvoice | None) -> None:
    """With a plan, the voucher's due date is that of the first installment not yet covered,
    so late fines, reminders and defaulter lists follow the plan automatically."""
    if inv is None:
        return
    plan = installments(db, inv.id)
    if not plan:
        return
    covered = ZERO
    for inst in plan:
        covered += inst.amount
        if inv.paid_amount < covered:
            inv.due_date = inst.due_date
            return
    inv.due_date = plan[-1].due_date


def overdue_amount(db, inv: FeeInvoice, as_of: date) -> Decimal:
    """Amount of an open voucher that is past due on `as_of` (respects installment plans)."""
    plan = installments(db, inv.id)
    if not plan:
        return inv.balance if inv.due_date < as_of else ZERO
    due = sum((i.amount for i in plan if i.due_date < as_of), ZERO)
    return max(ZERO, q(min(due, inv.net_amount + inv.fine_amount) - inv.paid_amount))


def cancel_invoice(db, inv: FeeInvoice, reason: str, user_id: int | None) -> None:
    _lock_and_refresh(db, inv)
    if inv.status == "cancelled":
        raise HTTPException(409, "Voucher already cancelled")
    if inv.paid_amount > 0:
        raise HTTPException(409, "Voucher has payments; reverse them before cancelling")
    amount = q(inv.net_amount + inv.fine_amount)
    inv.status = "cancelled"
    inv.cancelled_reason = reason
    ledger(db, campus_id=inv.campus_id, student_id=inv.student_id, entry_type="invoice_cancel",
           description=f"Cancelled {inv.invoice_no}: {reason}", credit=amount, invoice_id=inv.id,
           user_id=user_id)


def apply_late_fines(db, campus_id: int, as_of: date, user_id: int | None,
                     max_days: int = 30) -> dict:
    per_day = Decimal(_profile(db, campus_id).late_fee_per_day or 0)
    if per_day <= 0:
        return {"updated": 0, "total_fine": "0.00"}
    n, total = 0, ZERO
    overdue = (FeeInvoice.campus_id == campus_id, FeeInvoice.status.in_(("unpaid", "partial")),
               FeeInvoice.due_date < as_of)
    student_ids = db.scalars(select(FeeInvoice.student_id).where(*overdue).distinct()
                             .order_by(FeeInvoice.student_id)).all()
    for sid in student_ids:  # ascending order -> consistent lock ordering
        lock_student_account(db, sid)
        for inv in db.scalars(select(FeeInvoice).where(*overdue, FeeInvoice.student_id == sid)
                              .execution_options(populate_existing=True)):
            days = min((as_of - inv.due_date).days, max_days)
            target = q(per_day * days)
            if target > inv.fine_amount:
                diff = q(target - inv.fine_amount)
                inv.fine_amount = target
                refresh_status(inv)
                ledger(db, campus_id=campus_id, student_id=inv.student_id, entry_type="fine",
                       description=f"Late fine on {inv.invoice_no} ({days} days)", debit=diff,
                       invoice_id=inv.id, user_id=user_id, on=as_of)
                n += 1
                total += diff
    db.flush()
    return {"updated": n, "total_fine": str(q(total))}


def waive_fine(db, inv: FeeInvoice, amount: Decimal, reason: str, user_id: int | None) -> None:
    _lock_and_refresh(db, inv)
    amount = q(amount)
    if amount <= 0 or amount > inv.fine_amount:
        raise HTTPException(422, "Waiver must be between 0 and the current fine")
    if inv.status == "cancelled":
        raise HTTPException(409, "Voucher is cancelled")
    if inv.paid_amount > q(inv.net_amount + inv.fine_amount - amount):
        raise HTTPException(409, "Waiver would make the voucher overpaid")
    inv.fine_amount = q(inv.fine_amount - amount)
    refresh_status(inv)
    ledger(db, campus_id=inv.campus_id, student_id=inv.student_id, entry_type="adjustment",
           description=f"Fine waiver on {inv.invoice_no}: {reason}", credit=amount,
           invoice_id=inv.id, user_id=user_id)
