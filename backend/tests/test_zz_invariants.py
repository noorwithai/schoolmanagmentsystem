"""Whole-database money invariants, checked after every other test module has run
(named zz so pytest runs it last). These are the "no double counting" guarantees."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models import (
    Campus,
    EmployeeLoan,
    FeeInvoice,
    FeePayment,
    FeeRefund,
    FinanceCategory,
    FinanceEntry,
    MoneyAccount,
    PayrollRun,
    Payslip,
    PayslipLine,
    SalaryPayment,
    Student,
)
from app.services import fees as fee_svc
from app.services.finance import account_balances

Z = Decimal("0")


def _cat_net(db, campus_id: int, code: str, sign: int) -> Decimal:
    i, o = db.execute(select(func.coalesce(func.sum(FinanceEntry.amount_in), 0),
                             func.coalesce(func.sum(FinanceEntry.amount_out), 0))
                      .join(FinanceCategory, FinanceCategory.id == FinanceEntry.category_id)
                      .where(FinanceEntry.campus_id == campus_id, FinanceCategory.code == code)).one()
    return (Decimal(str(i)) - Decimal(str(o))) * sign


def test_fee_income_equals_receipts_minus_refunds(client):
    with SessionLocal() as db:
        for cid in db.scalars(select(Campus.id)):
            receipts = db.scalar(select(func.coalesce(func.sum(FeePayment.amount), 0)).where(
                FeePayment.campus_id == cid, FeePayment.status == "posted"))
            refunds = db.scalar(select(func.coalesce(func.sum(FeeRefund.amount), 0)).where(FeeRefund.campus_id == cid))
            assert _cat_net(db, cid, "FEE_INCOME", 1) == Decimal(str(receipts)) - Decimal(str(refunds))


def test_salary_expense_equals_payments_plus_recoveries(client):
    with SessionLocal() as db:
        for cid in db.scalars(select(Campus.id)):
            paid = db.scalar(select(func.coalesce(func.sum(SalaryPayment.amount), 0)).where(
                SalaryPayment.campus_id == cid, SalaryPayment.status == "posted"))
            recovered = db.scalar(select(func.coalesce(func.sum(PayslipLine.amount), 0))
                                  .join(Payslip, Payslip.id == PayslipLine.payslip_id)
                                  .join(PayrollRun, PayrollRun.id == Payslip.run_id)
                                  .where(Payslip.campus_id == cid, PayrollRun.status == "approved",
                                         PayslipLine.code == "LOAN"))
            assert _cat_net(db, cid, "SALARY", -1) == Decimal(str(paid)) + Decimal(str(recovered))


def test_staff_advance_balance_equals_outstanding_loans(client):
    with SessionLocal() as db:
        for cid in db.scalars(select(Campus.id)):
            outstanding = sum((ln.amount - ln.recovered_amount for ln in db.scalars(select(EmployeeLoan).where(
                EmployeeLoan.campus_id == cid, EmployeeLoan.status.in_(("active", "closed"))))), Z)
            assert _cat_net(db, cid, "STAFF_ADVANCE", -1) == outstanding


def test_account_balances_add_up(client):
    with SessionLocal() as db:
        for cid in db.scalars(select(Campus.id)):
            openings = sum((a.opening_balance for a in db.scalars(select(MoneyAccount).where(
                MoneyAccount.campus_id == cid))), Z)
            i, o = db.execute(select(func.coalesce(func.sum(FinanceEntry.amount_in), 0),
                                     func.coalesce(func.sum(FinanceEntry.amount_out), 0))
                              .where(FinanceEntry.campus_id == cid, FinanceEntry.account_id.is_not(None))).one()
            assert sum(account_balances(db, cid).values(), Z) == openings + Decimal(str(i)) - Decimal(str(o))


def test_payslip_paid_matches_payments(client):
    with SessionLocal() as db:
        for s in db.scalars(select(Payslip)):
            paid = db.scalar(select(func.coalesce(func.sum(SalaryPayment.amount), 0)).where(
                SalaryPayment.payslip_id == s.id, SalaryPayment.status == "posted"))
            assert s.paid_amount == Decimal(str(paid)) and Z <= s.paid_amount <= s.net_amount


def test_student_ledgers_still_balance(client):
    with SessionLocal() as db:
        for sid in db.scalars(select(Student.id)):
            open_total = sum((i.balance for i in db.scalars(select(FeeInvoice).where(
                FeeInvoice.student_id == sid))), Z)
            assert fee_svc.ledger_balance(db, sid) == open_total - fee_svc.student_credit(db, sid), sid
