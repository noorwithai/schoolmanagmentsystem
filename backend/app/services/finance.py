"""Accounts & finance engine. Runs inside the caller's transaction; callers commit.

Single source of truth for money: `finance_entries`. Other modules post through
`post_system()` with a (source_type, source_id) key; a partial unique index guarantees one
posted entry per source, so fee collections and salaries are never counted twice.
Corrections are reversing entries (see `reverse_entry`), never edits.
"""
from __future__ import annotations

import calendar
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import case, func, select

from app.models import (
    FeePayment,
    FeeRefund,
    FeeInvoice,
    FinanceBill,
    FinanceCategory,
    FinanceEntry,
    MoneyAccount,
    SchoolProfile,
    Student,
)
from app.models.base import ZERO
from app.models.finance import DEFAULT_ACCOUNTS, DEFAULT_CATEGORIES, SYSTEM_CATEGORIES
from app.services.common import next_number
from app.services.fees import q

VOUCHER_PREFIX = {"in": "RV", "out": "PV", "transfer": "TV", "adjustment": "JV"}


# ---------------------------------------------------------------- setup
def ensure_defaults(db, campus_id: int) -> None:
    """Create the reserved categories, default categories and money accounts (idempotent)."""
    have_cat = set(db.scalars(select(FinanceCategory.code).where(FinanceCategory.campus_id == campus_id)))
    for code, (name, ctype) in SYSTEM_CATEGORIES.items():
        if code not in have_cat:
            db.add(FinanceCategory(campus_id=campus_id, code=code, name=name, category_type=ctype,
                                   is_system=True))
    if not have_cat:  # first time only, so deleted/renamed defaults are not resurrected
        for code, name, ctype in DEFAULT_CATEGORIES:
            db.add(FinanceCategory(campus_id=campus_id, code=code, name=name, category_type=ctype))
    if not db.scalar(select(func.count()).select_from(MoneyAccount)
                     .where(MoneyAccount.campus_id == campus_id)):
        for code, name, atype, methods in DEFAULT_ACCOUNTS:
            db.add(MoneyAccount(campus_id=campus_id, code=code, name=name, account_type=atype,
                                receives_methods=methods, opening_balance=ZERO))
    db.flush()


def category(db, campus_id: int, code: str) -> FinanceCategory:
    c = db.scalar(select(FinanceCategory).where(FinanceCategory.campus_id == campus_id,
                                                FinanceCategory.code == code))
    if c is None:
        ensure_defaults(db, campus_id)
        c = db.scalar(select(FinanceCategory).where(FinanceCategory.campus_id == campus_id,
                                                    FinanceCategory.code == code))
    return c


def account_for_method(db, campus_id: int, method: str) -> MoneyAccount:
    """The money account a payment method lands in (configurable per account)."""
    accounts = list(db.scalars(select(MoneyAccount).where(MoneyAccount.campus_id == campus_id,
                                                          MoneyAccount.is_active.is_(True))
                               .order_by(MoneyAccount.id)))
    if not accounts:
        ensure_defaults(db, campus_id)
        return account_for_method(db, campus_id, method)
    for a in accounts:
        if method in {m.strip() for m in (a.receives_methods or "").split(",")}:
            return a
    return next((a for a in accounts if a.account_type == "cash"), accounts[0])


def get_account(db, campus_id: int, account_id: int) -> MoneyAccount:
    a = db.get(MoneyAccount, account_id)
    if a is None or a.campus_id != campus_id:
        raise HTTPException(404, "Money account not found")
    if not a.is_active:
        raise HTTPException(422, f"Account '{a.name}' is inactive")
    return a


# ---------------------------------------------------------------- posting
def _voucher_no(db, campus_id: int, direction: str, on: date) -> str:
    prefix = VOUCHER_PREFIX[direction]
    return f"{prefix}-{on.year}-{next_number(db, campus_id, f'voucher:{prefix}:{on.year}'):05d}"


def post(db, *, campus_id: int, entry_date: date, kind: str, description: str,
         amount_in: Decimal = ZERO, amount_out: Decimal = ZERO, account_id: int | None,
         category_id: int | None, party: str | None = None, method: str | None = None,
         reference: str | None = None, source_type: str = "manual", source_id: int | None = None,
         bill_id: int | None = None, transfer_group: str | None = None,
         idempotency_key: str | None = None, user_id: int | None = None,
         voucher_no: str | None = None) -> FinanceEntry:
    amount_in, amount_out = q(amount_in), q(amount_out)
    if (amount_in > 0) == (amount_out > 0):
        raise HTTPException(422, "An entry must have either an amount in or an amount out")
    direction = ("transfer" if kind == "transfer" else "adjustment" if account_id is None
                 else "in" if amount_in > 0 else "out")
    e = FinanceEntry(campus_id=campus_id, entry_date=entry_date, kind=kind, account_id=account_id,
                     category_id=category_id, amount_in=amount_in, amount_out=amount_out,
                     party=(party or None) and party[:150], method=method, reference=reference,
                     description=description[:300], source_type=source_type, source_id=source_id,
                     bill_id=bill_id, transfer_group=transfer_group, idempotency_key=idempotency_key,
                     created_by_id=user_id, status="posted",
                     voucher_no=voucher_no or _voucher_no(db, campus_id, direction, entry_date))
    db.add(e)
    db.flush()
    return e


def posted_for(db, campus_id: int, source_type: str, source_id: int) -> FinanceEntry | None:
    return db.scalar(select(FinanceEntry).where(FinanceEntry.campus_id == campus_id,
                                                FinanceEntry.source_type == source_type,
                                                FinanceEntry.source_id == source_id,
                                                FinanceEntry.status == "posted"))


def post_system(db, *, campus_id: int, source_type: str, source_id: int, **kw) -> FinanceEntry:
    """Idempotent posting for module-generated money movements."""
    existing = posted_for(db, campus_id, source_type, source_id)
    if existing:
        return existing
    return post(db, campus_id=campus_id, source_type=source_type, source_id=source_id, **kw)


def reverse_entry(db, entry: FinanceEntry, reason: str, user_id: int | None,
                  on: date | None = None) -> FinanceEntry:
    """Post the mirror image of `entry` (dated `on`, default today) and flag the original."""
    db.refresh(entry, with_for_update=True)
    if entry.status != "posted":
        raise HTTPException(409, f"Entry {entry.voucher_no} is already reversed")
    if entry.source_type == "reversal":
        raise HTTPException(409, "A reversal entry cannot itself be reversed")
    on = on or date.today()
    if on < entry.entry_date:
        raise HTTPException(422, "Reversal date cannot be before the original entry")
    if entry.bill_id:
        bill = db.get(FinanceBill, entry.bill_id, with_for_update=True, populate_existing=True)
        bill.paid_amount = q(bill.paid_amount - entry.amount_out)
        _bill_status(bill)
    rev = post(db, campus_id=entry.campus_id, entry_date=on, kind=entry.kind,
               amount_in=entry.amount_out, amount_out=entry.amount_in, account_id=entry.account_id,
               category_id=entry.category_id, party=entry.party, method=entry.method,
               reference=entry.voucher_no, description=f"Reversal of {entry.voucher_no}: {reason}",
               source_type="reversal", source_id=entry.id, transfer_group=entry.transfer_group,
               user_id=user_id)
    entry.status = "reversed"
    entry.reversal_reason = reason
    entry.reversed_at = datetime.now(UTC)
    db.flush()
    return rev


def reverse_source(db, campus_id: int, source_type: str, source_id: int, reason: str,
                   user_id: int | None, on: date | None = None) -> FinanceEntry | None:
    e = posted_for(db, campus_id, source_type, source_id)
    return reverse_entry(db, e, reason, user_id, on) if e else None


def reverse_manual(db, entry: FinanceEntry, reason: str, user_id: int | None,
                   on: date | None = None) -> list[FinanceEntry]:
    """User-initiated reversal. System postings must be corrected in their own module."""
    if entry.source_type != "manual":
        raise HTTPException(409, "This entry was posted by another module (fees, payroll, library, "
                                 "transport or inventory); correct it there instead")
    targets = [entry]
    if entry.transfer_group:  # reverse both legs of a transfer together
        targets = list(db.scalars(select(FinanceEntry).where(
            FinanceEntry.transfer_group == entry.transfer_group, FinanceEntry.source_type == "manual")))
    return [reverse_entry(db, t, reason, user_id, on) for t in targets]


# ---------------------------------------------------------------- manual entries
def _manual_category(db, campus_id: int, category_id: int, expected: str) -> FinanceCategory:
    c = db.get(FinanceCategory, category_id)
    if c is None or c.campus_id != campus_id:
        raise HTTPException(404, "Category not found")
    if c.is_system:
        raise HTTPException(422, f"'{c.name}' is posted automatically by the fee/payroll modules "
                                 "and cannot be used for manual entries (prevents double counting)")
    if not c.is_active:
        raise HTTPException(422, f"Category '{c.name}' is inactive")
    if expected == "income" and c.category_type not in ("income", "balance"):
        raise HTTPException(422, f"'{c.name}' is not an income category")
    if expected == "expense" and c.category_type not in ("expense", "balance"):
        raise HTTPException(422, f"'{c.name}' is not an expense category")
    return c


def module_expense_category(db, campus_id: int, category_id: int | None, default_code: str) -> FinanceCategory:
    """Expense category for a module posting: the one chosen, else the campus default (if still active)."""
    if category_id:
        return _manual_category(db, campus_id, category_id, "expense")
    c = category(db, campus_id, default_code)
    if c is None or not c.is_active or c.category_type != "expense":
        raise HTTPException(422, "Choose an expense category for this payment")
    return c


def _existing_by_key(db, key: str | None) -> FinanceEntry | None:
    return db.scalar(select(FinanceEntry).where(FinanceEntry.idempotency_key == key)) if key else None


def create_manual(db, *, campus_id: int, kind: str, account_id: int, category_id: int,
                  amount: Decimal, entry_date: date, description: str, party: str | None,
                  method: str | None, reference: str | None, idempotency_key: str,
                  user_id: int | None, bill_id: int | None = None) -> tuple[FinanceEntry, bool]:
    existing = _existing_by_key(db, idempotency_key)
    if existing:
        return existing, False
    if entry_date > date.today():
        raise HTTPException(422, "Entry date cannot be in the future")
    acct = get_account(db, campus_id, account_id)
    cat = _manual_category(db, campus_id, category_id, kind)
    amount = q(amount)
    e = post(db, campus_id=campus_id, entry_date=entry_date, kind=kind, account_id=acct.id,
             category_id=cat.id, amount_in=amount if kind == "income" else ZERO,
             amount_out=amount if kind == "expense" else ZERO, party=party, method=method,
             reference=reference, description=description, bill_id=bill_id,
             idempotency_key=idempotency_key, user_id=user_id)
    return e, True


def create_transfer(db, *, campus_id: int, from_account_id: int, to_account_id: int,
                    amount: Decimal, entry_date: date, description: str, reference: str | None,
                    idempotency_key: str, user_id: int | None) -> tuple[list[FinanceEntry], bool]:
    existing = _existing_by_key(db, f"{idempotency_key}:out")
    if existing:
        return list(db.scalars(select(FinanceEntry).where(
            FinanceEntry.transfer_group == existing.transfer_group))), False
    if from_account_id == to_account_id:
        raise HTTPException(422, "Choose two different accounts")
    if entry_date > date.today():
        raise HTTPException(422, "Entry date cannot be in the future")
    a, b = get_account(db, campus_id, from_account_id), get_account(db, campus_id, to_account_id)
    group, amount = str(uuid.uuid4()), q(amount)
    vno = _voucher_no(db, campus_id, "transfer", entry_date)
    common = dict(campus_id=campus_id, entry_date=entry_date, kind="transfer", category_id=None,
                  reference=reference, transfer_group=group, user_id=user_id, voucher_no=vno)
    out = post(db, account_id=a.id, amount_out=amount, description=f"Transfer to {b.name}: {description}",
               idempotency_key=f"{idempotency_key}:out", **common)
    inn = post(db, account_id=b.id, amount_in=amount, description=f"Transfer from {a.name}: {description}",
               idempotency_key=f"{idempotency_key}:in", **common)
    return [out, inn], True


# ---------------------------------------------------------------- bills (payable)
def _bill_status(bill: FinanceBill) -> None:
    if bill.status == "cancelled":
        return
    bill.status = ("paid" if bill.paid_amount >= bill.amount else
                   "partial" if bill.paid_amount > 0 else "unpaid")


def create_bill(db, *, campus_id: int, vendor: str, description: str, category_id: int,
                amount: Decimal, bill_date: date, due_date: date, vendor_reference: str | None,
                user_id: int | None) -> FinanceBill:
    cat = _manual_category(db, campus_id, category_id, "expense")
    if due_date < bill_date:
        raise HTTPException(422, "Due date cannot be before the bill date")
    bill = FinanceBill(campus_id=campus_id, vendor=vendor, description=description, category_id=cat.id,
                       amount=q(amount), paid_amount=ZERO, status="unpaid", bill_date=bill_date,
                       due_date=due_date, vendor_reference=vendor_reference, created_by_id=user_id,
                       bill_no=f"BILL-{bill_date.year}-{next_number(db, campus_id, f'bill:{bill_date.year}'):05d}")
    db.add(bill)
    db.flush()
    return bill


def pay_bill(db, bill: FinanceBill, *, account_id: int, amount: Decimal, paid_on: date,
             method: str | None, reference: str | None, idempotency_key: str,
             user_id: int | None) -> tuple[FinanceEntry, bool]:
    existing = _existing_by_key(db, idempotency_key)
    if existing:
        return existing, False
    db.refresh(bill, with_for_update=True)
    if bill.status in ("paid", "cancelled"):
        raise HTTPException(409, f"Bill {bill.bill_no} is {bill.status}")
    amount = q(amount)
    if amount > bill.balance:
        raise HTTPException(422, f"Amount exceeds the bill balance of {bill.balance:,.2f}")
    e, _ = create_manual(db, campus_id=bill.campus_id, kind="expense", account_id=account_id,
                         category_id=bill.category_id, amount=amount, entry_date=paid_on,
                         description=f"Payment of {bill.bill_no}: {bill.description}", party=bill.vendor,
                         method=method, reference=reference, idempotency_key=idempotency_key,
                         user_id=user_id, bill_id=bill.id)
    bill.paid_amount = q(bill.paid_amount + amount)
    _bill_status(bill)
    db.flush()
    return e, True


def cancel_bill(db, bill: FinanceBill, reason: str) -> None:
    db.refresh(bill, with_for_update=True)
    if bill.status == "cancelled":
        raise HTTPException(409, "Bill already cancelled")
    if bill.paid_amount > 0:
        raise HTTPException(409, "Bill has payments; reverse them first")
    bill.status, bill.cancelled_reason = "cancelled", reason


# ---------------------------------------------------------------- fee module hooks
def _student_name(db, student_id: int) -> str:
    st = db.get(Student, student_id)
    return f"{st.full_name} ({st.admission_no})" if st else f"Student #{student_id}"


def on_fee_payment(db, pay: FeePayment, user_id: int | None = None) -> FinanceEntry:
    acct = account_for_method(db, pay.campus_id, pay.method)
    return post_system(db, campus_id=pay.campus_id, source_type="fee_payment", source_id=pay.id,
                       entry_date=pay.paid_on, kind="income", account_id=acct.id,
                       category_id=category(db, pay.campus_id, "FEE_INCOME").id, amount_in=pay.amount,
                       party=_student_name(db, pay.student_id), method=pay.method,
                       reference=pay.receipt_no, description=f"Fee receipt {pay.receipt_no}",
                       user_id=user_id)


def on_fee_payment_reversed(db, pay: FeePayment, reason: str, user_id: int | None) -> None:
    if posted_for(db, pay.campus_id, "fee_payment", pay.id) is None:
        on_fee_payment(db, pay, user_id)  # payment predates the accounts module
    reverse_source(db, pay.campus_id, "fee_payment", pay.id, reason, user_id)


def on_fee_refund(db, refund: FeeRefund, user_id: int | None) -> FinanceEntry:
    acct = account_for_method(db, refund.campus_id, refund.method)
    return post_system(db, campus_id=refund.campus_id, source_type="fee_refund", source_id=refund.id,
                       entry_date=refund.refunded_on, kind="income", account_id=acct.id,
                       category_id=category(db, refund.campus_id, "FEE_INCOME").id,
                       amount_out=refund.amount, party=_student_name(db, refund.student_id),
                       method=refund.method, reference=refund.refund_no,
                       description=f"Fee refund {refund.refund_no}: {refund.reason}", user_id=user_id)


def backfill_fee_payments(db, campus_id: int) -> int:
    """Post fee receipts recorded before the accounts module existed (idempotent)."""
    posted_ids = select(FinanceEntry.source_id).where(FinanceEntry.campus_id == campus_id,
                                                      FinanceEntry.source_type == "fee_payment")
    n = 0
    for pay in db.scalars(select(FeePayment).where(FeePayment.campus_id == campus_id,
                                                   FeePayment.id.not_in(posted_ids))
                          .order_by(FeePayment.paid_on, FeePayment.id)):
        on_fee_payment(db, pay, pay.received_by_id)
        if pay.status == "reversed":
            on = (pay.reversed_at.date() if pay.reversed_at else pay.paid_on)
            reverse_source(db, campus_id, "fee_payment", pay.id, pay.reversal_reason or "reversed",
                           pay.reversed_by_id, max(on, pay.paid_on))
        n += 1
    return n


# ---------------------------------------------------------------- balances & reports
def _signed(col_in, col_out, sign: int):
    return func.coalesce(func.sum(col_in - col_out), 0) if sign > 0 else \
        func.coalesce(func.sum(col_out - col_in), 0)


def account_balances(db, campus_id: int, as_of: date | None = None,
                     before: date | None = None) -> dict[int, Decimal]:
    """Balance per money account: opening + in - out, up to `as_of` (inclusive) or `before`."""
    stmt = (select(FinanceEntry.account_id, _signed(FinanceEntry.amount_in, FinanceEntry.amount_out, 1))
            .where(FinanceEntry.campus_id == campus_id, FinanceEntry.account_id.is_not(None))
            .group_by(FinanceEntry.account_id))
    if as_of:
        stmt = stmt.where(FinanceEntry.entry_date <= as_of)
    if before:
        stmt = stmt.where(FinanceEntry.entry_date < before)
    moves = {a: Decimal(str(v)) for a, v in db.execute(stmt)}
    return {a.id: q(a.opening_balance + moves.get(a.id, ZERO))
            for a in db.scalars(select(MoneyAccount).where(MoneyAccount.campus_id == campus_id))}


def income_expenditure(db, campus_id: int, start: date, end: date) -> dict:
    """Income & expenditure (cash basis). Balance-type categories and transfers excluded."""
    rows = db.execute(
        select(FinanceCategory.id, FinanceCategory.name, FinanceCategory.category_type,
               func.coalesce(func.sum(FinanceEntry.amount_in), 0),
               func.coalesce(func.sum(FinanceEntry.amount_out), 0))
        .join(FinanceEntry, FinanceEntry.category_id == FinanceCategory.id)
        .where(FinanceEntry.campus_id == campus_id, FinanceEntry.entry_date.between(start, end),
               FinanceCategory.category_type.in_(("income", "expense")))
        .group_by(FinanceCategory.id, FinanceCategory.name, FinanceCategory.category_type)
        .order_by(FinanceCategory.name)).all()
    income, expense = [], []
    for cid, name, ctype, i, o in rows:
        i, o = Decimal(str(i)), Decimal(str(o))
        if ctype == "income":
            income.append({"category_id": cid, "name": name, "amount": q(i - o)})
        else:
            expense.append({"category_id": cid, "name": name, "amount": q(o - i)})
    ti = q(sum((r["amount"] for r in income), ZERO))
    te = q(sum((r["amount"] for r in expense), ZERO))
    return {"start": start, "end": end, "income": income, "expenses": expense,
            "total_income": ti, "total_expenses": te, "surplus": q(ti - te)}


def month_bounds(period: str) -> tuple[date, date]:
    y, m = map(int, period.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def cashbook(db, campus_id: int, start: date, end: date, account_id: int | None = None) -> dict:
    accounts = {a.id: a for a in db.scalars(select(MoneyAccount).where(MoneyAccount.campus_id == campus_id))}
    if account_id and account_id not in accounts:
        raise HTTPException(404, "Money account not found")
    opening_all = account_balances(db, campus_id, before=start)
    opening = opening_all[account_id] if account_id else q(sum(opening_all.values(), ZERO))
    stmt = (select(FinanceEntry).where(FinanceEntry.campus_id == campus_id,
                                       FinanceEntry.account_id.is_not(None),
                                       FinanceEntry.entry_date.between(start, end))
            .order_by(FinanceEntry.entry_date, FinanceEntry.id))
    if account_id:
        stmt = stmt.where(FinanceEntry.account_id == account_id)
    cats = dict(db.execute(select(FinanceCategory.id, FinanceCategory.name)
                           .where(FinanceCategory.campus_id == campus_id)).all())
    running, rows, tin, tout = opening, [], ZERO, ZERO
    for e in db.scalars(stmt):  # in the all-accounts view the two legs of a transfer cancel out
        running = q(running + e.amount_in - e.amount_out)
        tin += e.amount_in
        tout += e.amount_out
        rows.append({**entry_dict(e, accounts, cats), "balance": running})
    return {"start": start, "end": end, "account_id": account_id, "opening_balance": opening,
            "total_in": q(tin), "total_out": q(tout), "closing_balance": running, "entries": rows}


def entry_dict(e: FinanceEntry, accounts: dict, cats: dict) -> dict:
    acct = accounts.get(e.account_id)
    return {"id": e.id, "voucher_no": e.voucher_no, "date": e.entry_date, "kind": e.kind,
            "account_id": e.account_id, "account": acct.name if acct else None,
            "category_id": e.category_id, "category": cats.get(e.category_id),
            "amount_in": e.amount_in, "amount_out": e.amount_out, "party": e.party,
            "method": e.method, "reference": e.reference, "description": e.description,
            "source_type": e.source_type, "source_id": e.source_id, "status": e.status,
            "reversal_reason": e.reversal_reason, "bill_id": e.bill_id}


def receivables_payables(db, campus_id: int, as_of: date) -> dict:
    from app.models import EmployeeLoan, Payslip, PayrollRun  # local: payroll imports finance
    buckets = {"0-30": ZERO, "31-60": ZERO, "61-90": ZERO, "90+": ZERO, "not_due": ZERO}
    fee_total = ZERO
    for inv in db.scalars(select(FeeInvoice).where(FeeInvoice.campus_id == campus_id,
                                                   FeeInvoice.status.in_(("unpaid", "partial")))):
        bal = inv.balance
        fee_total += bal
        days = (as_of - inv.due_date).days
        key = ("not_due" if days <= 0 else "0-30" if days <= 30 else "31-60" if days <= 60
               else "61-90" if days <= 90 else "90+")
        buckets[key] += bal
    advances = db.scalar(select(func.coalesce(func.sum(EmployeeLoan.amount - EmployeeLoan.recovered_amount), 0))
                         .where(EmployeeLoan.campus_id == campus_id, EmployeeLoan.status == "active"))
    bills = list(db.scalars(select(FinanceBill).where(FinanceBill.campus_id == campus_id,
                                                      FinanceBill.status.in_(("unpaid", "partial")))
                            .order_by(FinanceBill.due_date)))
    salary_due = db.scalar(select(func.coalesce(func.sum(Payslip.net_amount - Payslip.paid_amount), 0))
                           .join(PayrollRun, PayrollRun.id == Payslip.run_id)
                           .where(Payslip.campus_id == campus_id, PayrollRun.status == "approved"))
    bills_total = q(sum((b.balance for b in bills), ZERO))
    return {"as_of": as_of,
            "receivable": {"fees": q(fee_total), "fee_aging": {k: q(v) for k, v in buckets.items()},
                           "staff_advances": q(Decimal(str(advances)))},
            "payable": {"bills": bills_total, "salaries": q(Decimal(str(salary_due))),
                        "bill_list": [{"id": b.id, "bill_no": b.bill_no, "vendor": b.vendor,
                                       "due_date": b.due_date, "balance": q(b.balance),
                                       "overdue": b.due_date < as_of} for b in bills]}}


def annual_report(db, campus_id: int, fy_start: date) -> dict:
    """12 months of income / expenditure from the financial-year start month."""
    months, ti, te = [], ZERO, ZERO
    y, m = fy_start.year, fy_start.month
    per_cat: dict[tuple[str, str], list[Decimal]] = defaultdict(lambda: [ZERO] * 12)
    for i in range(12):
        start = date(y, m, 1)
        end = date(y, m, calendar.monthrange(y, m)[1])
        r = income_expenditure(db, campus_id, start, end)
        months.append({"period": f"{y}-{m:02d}", "income": r["total_income"],
                       "expenses": r["total_expenses"], "surplus": r["surplus"]})
        for row in r["income"]:
            per_cat[("income", row["name"])][i] = row["amount"]
        for row in r["expenses"]:
            per_cat[("expense", row["name"])][i] = row["amount"]
        ti += r["total_income"]
        te += r["total_expenses"]
        m += 1
        if m > 12:
            y, m = y + 1, 1
    cats = [{"type": t, "name": n, "months": v, "total": q(sum(v, ZERO))}
            for (t, n), v in sorted(per_cat.items())]
    return {"fy_start": fy_start, "months": months, "categories": cats,
            "total_income": q(ti), "total_expenses": q(te), "surplus": q(ti - te)}


def fy_start_for(db, campus_id: int, on: date) -> date:
    p = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id))
    sm = (p.financial_year_start_month if p else 7) or 7
    return date(on.year if on.month >= sm else on.year - 1, sm, 1)


def month_totals(db, campus_id: int, start: date, end: date) -> tuple[Decimal, Decimal]:
    """(income, expenses) for the dashboard — same rules as income_expenditure."""
    inc = case((FinanceCategory.category_type == "income", FinanceEntry.amount_in - FinanceEntry.amount_out),
               else_=0)
    exp = case((FinanceCategory.category_type == "expense", FinanceEntry.amount_out - FinanceEntry.amount_in),
               else_=0)
    i, e = db.execute(select(func.coalesce(func.sum(inc), 0), func.coalesce(func.sum(exp), 0))
                      .join(FinanceCategory, FinanceCategory.id == FinanceEntry.category_id)
                      .where(FinanceEntry.campus_id == campus_id,
                             FinanceEntry.entry_date.between(start, end))).one()
    return q(Decimal(str(i))), q(Decimal(str(e)))
