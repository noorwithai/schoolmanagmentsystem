"""Payroll engine: payslip calculation, bonus schemes, approval, salary payments, loans.

Runs inside the caller's transaction; callers commit. Money moves are posted to accounts
through app.services.finance with unique source keys, so nothing is counted twice:
  staff_advance (loan/advance paid out), salary_payment (salary paid),
  salary_recovery + advance_recovered (non-cash: advance recovered from a salary).
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models import (
    BonusScheme,
    BonusTier,
    Employee,
    EmployeeAttendance,
    EmployeeLoan,
    PayrollRun,
    Payslip,
    PayslipLine,
    PerformanceScore,
    SalaryComponent,
    SalaryPayment,
    SchoolProfile,
)
from app.models.base import ZERO
from app.services import finance
from app.services.common import next_number
from app.services.fees import q

DEFAULT_BONUS_TIERS = [(60, 5), (80, 10), (100, 20)]  # threshold % -> % of basic salary
DEDUCTION_ORDER = ("ABSENT", "HALFDAY", "LATE", "COMP", "MANUAL", "LOAN")


# ---------------------------------------------------------------- setup
def ensure_default_bonus_scheme(db, campus_id: int) -> None:
    if db.scalar(select(func.count()).select_from(BonusScheme).where(BonusScheme.campus_id == campus_id)):
        return
    s = BonusScheme(campus_id=campus_id, name="Result performance bonus", category="Academic results",
                    metric="manual", applies_to="teaching", formula="step",
                    amount_type="percent_of_basic", min_service_months=3, min_attendance_percent=0,
                    is_active=True,
                    description="Score = pass percentage of the teacher's classes, entered by the "
                                "principal after results. 60% / 80% / 100% earn 5% / 10% / 20% of basic.")
    s.tiers = [BonusTier(threshold_percent=Decimal(t), amount=Decimal(a)) for t, a in DEFAULT_BONUS_TIERS]
    db.add(s)
    db.flush()


def _profile(db, campus_id: int) -> SchoolProfile:
    return db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id)) \
        or SchoolProfile(campus_id=campus_id, payroll_days_basis=30, late_marks_per_deduction=3,
                         overtime_rate_per_hour=0)


# ---------------------------------------------------------------- attendance & bonus inputs
def attendance_tally(db, employee_id: int, start: date, end: date) -> dict[str, int]:
    rows = db.execute(select(EmployeeAttendance.status, func.count())
                      .where(EmployeeAttendance.employee_id == employee_id,
                             EmployeeAttendance.date.between(start, end))
                      .group_by(EmployeeAttendance.status)).all()
    t = {k: 0 for k in ("present", "absent", "leave", "late", "half_day", "holiday")}
    t.update({s: n for s, n in rows})
    return t


def attendance_percent(t: dict[str, int]) -> Decimal | None:
    """Same rule as student attendance: present & late = 1, half day = 0.5, holidays excluded."""
    marked = t["present"] + t["late"] + t["half_day"] + t["absent"] + t["leave"]
    if marked == 0:
        return None
    return q((Decimal(t["present"] + t["late"]) + Decimal(t["half_day"]) / 2) * 100 / marked)


def months_of_service(joining: date, on: date) -> int:
    return (on.year - joining.year) * 12 + on.month - joining.month - (1 if on.day < joining.day else 0)


def bonus_for(db, scheme: BonusScheme, emp: Employee, period: str, end: date,
              tally: dict[str, int]) -> tuple[Decimal, str] | None:
    """Bonus amount and an explanation, or None when not eligible / no tier reached."""
    if not scheme.is_active or not scheme.tiers:
        return None
    if scheme.applies_to != "all" and emp.employee_type != scheme.applies_to:
        return None
    if months_of_service(emp.joining_date, end) < scheme.min_service_months:
        return None
    att = attendance_percent(tally)
    if scheme.min_attendance_percent and (att is None or att < scheme.min_attendance_percent):
        return None
    if scheme.metric == "manual":
        ps = db.scalar(select(PerformanceScore).where(PerformanceScore.scheme_id == scheme.id,
                                                      PerformanceScore.employee_id == emp.id,
                                                      PerformanceScore.period == period))
        score = ps.score if ps else None
    else:  # teacher_attendance
        score = att
    if score is None:
        return None
    reached = [t for t in scheme.tiers if Decimal(t.threshold_percent) <= score]
    if not reached:
        return None
    tier = max(reached, key=lambda t: t.threshold_percent)
    base = q(Decimal(emp.basic_salary) * tier.amount / 100) if scheme.amount_type == "percent_of_basic" \
        else q(tier.amount)
    amount = q(base * score / 100) if scheme.formula == "linear" else base
    if amount <= 0:
        return None
    how = f"{scheme.name}: score {score:.1f}% reached the {tier.threshold_percent:.0f}% tier"
    return amount, how


# ---------------------------------------------------------------- payslip calculation
def eligible_employees(db, campus_id: int, start: date, end: date) -> list[Employee]:
    return list(db.scalars(select(Employee).where(
        Employee.campus_id == campus_id, Employee.deleted_at.is_(None), Employee.joining_date <= end,
        (Employee.status == "active") | (Employee.leaving_date.is_not(None) & (Employee.leaving_date >= start)))
        .order_by(Employee.employee_no, Employee.id)))


def _cap_deductions(lines: list[PayslipLine], gross: Decimal) -> None:
    """Never let deductions exceed earnings: trim in DEDUCTION_ORDER, loan recovery last."""
    room = gross
    for code in DEDUCTION_ORDER:
        for ln in [x for x in lines if x.kind == "deduction" and x.code == code]:
            take = min(ln.amount, max(room, ZERO))
            if take < ln.amount and not ln.is_manual:
                ln.description = (ln.description + " (limited to available salary)")[:150]
            ln.amount = q(take)
            room -= take


def compute_slip(db, run: PayrollRun, emp: Employee, slip: Payslip | None = None) -> Payslip:
    start, end = finance.month_bounds(run.period)
    days = (end - start).days + 1
    prof = _profile(db, run.campus_id)
    basis = prof.payroll_days_basis or days
    emp_start = max(start, emp.joining_date)
    emp_end = min(end, emp.leaving_date) if emp.leaving_date else end
    employed = max((emp_end - emp_start).days + 1, 0)
    factor = Decimal(employed) / Decimal(days)
    basic = Decimal(emp.basic_salary)
    per_day = basic / Decimal(basis)
    t = attendance_tally(db, emp.id, emp_start, emp_end)

    if slip is None:
        slip = Payslip(campus_id=run.campus_id, run_id=run.id, employee_id=emp.id, overtime_hours=ZERO,
                       paid_amount=ZERO, status="unpaid",
                       slip_no=f"PS-{run.period}-{next_number(db, run.campus_id, f'payslip:{run.period}'):04d}")
        db.add(slip)
        manual: list[PayslipLine] = []
    else:
        manual = [PayslipLine(kind=x.kind, code="MANUAL", description=x.description, amount=x.amount,
                              is_manual=True) for x in slip.lines if x.is_manual]
        slip.lines.clear()
    lines: list[PayslipLine] = []

    def add(kind: str, code: str, desc: str, amount: Decimal, ref_id: int | None = None) -> None:
        amount = q(amount)
        if amount > 0:
            lines.append(PayslipLine(kind=kind, code=code, description=desc[:150], amount=amount,
                                     ref_id=ref_id))

    prorate = f" ({employed}/{days} days)" if employed < days else ""
    add("earning", "BASIC", f"Basic salary{prorate}", basic * factor)
    comps = list(db.scalars(select(SalaryComponent).where(SalaryComponent.employee_id == emp.id,
                                                          SalaryComponent.is_active.is_(True))
                            .order_by(SalaryComponent.id)))
    for c in comps:
        if c.kind == "allowance":
            add("earning", "ALLOW", c.name + prorate, c.amount * factor)
    ot_hours = Decimal(slip.overtime_hours or 0)
    if ot_hours > 0 and prof.overtime_rate_per_hour:
        add("earning", "OT", f"Overtime {ot_hours:g} h @ {prof.overtime_rate_per_hour}/h",
            ot_hours * prof.overtime_rate_per_hour)
    for scheme in db.scalars(select(BonusScheme).where(BonusScheme.campus_id == run.campus_id,
                                                       BonusScheme.is_active.is_(True))
                             .order_by(BonusScheme.id)):
        b = bonus_for(db, scheme, emp, run.period, end, t)
        if b:
            add("earning", "BONUS", b[1], b[0], ref_id=scheme.id)
    lines += [m for m in manual if m.kind == "earning"]

    rate = f"@ {q(per_day):,.2f}/day"
    if t["absent"]:
        add("deduction", "ABSENT", f"Absent {t['absent']} day(s) {rate}", per_day * t["absent"])
    if t["half_day"]:
        add("deduction", "HALFDAY", f"Half day x{t['half_day']} {rate}", per_day * t["half_day"] / 2)
    if prof.late_marks_per_deduction and t["late"] >= prof.late_marks_per_deduction:
        n = t["late"] // prof.late_marks_per_deduction
        add("deduction", "LATE", f"{t['late']} late arrivals = {n} day(s) "
                                 f"(every {prof.late_marks_per_deduction} lates) {rate}", per_day * n)
    for c in comps:
        if c.kind == "deduction":
            add("deduction", "COMP", c.name + prorate, c.amount * factor)
    lines += [m for m in manual if m.kind == "deduction"]
    for loan in db.scalars(select(EmployeeLoan).where(EmployeeLoan.employee_id == emp.id,
                                                      EmployeeLoan.status == "active",
                                                      EmployeeLoan.issued_on <= end)
                           .order_by(EmployeeLoan.issued_on, EmployeeLoan.id)):
        add("deduction", "LOAN", f"{loan.kind.title()} recovery {loan.loan_no} "
                                 f"(balance {q(loan.outstanding):,.2f})",
            min(loan.installment_amount, loan.outstanding), ref_id=loan.id)

    gross = q(sum((x.amount for x in lines if x.kind == "earning"), ZERO))
    _cap_deductions(lines, gross)
    lines = [x for x in lines if x.amount > 0 or x.is_manual]
    ded = q(sum((x.amount for x in lines if x.kind == "deduction"), ZERO))
    slip.lines.extend(lines)
    slip.designation = emp.designation
    slip.basic_salary = q(basic)
    slip.days_in_period, slip.employed_days = days, employed
    slip.present_days = Decimal(t["present"] + t["late"]) + Decimal(t["half_day"]) / 2
    slip.absent_days, slip.leave_days, slip.late_days = t["absent"], t["leave"], t["late"]
    slip.half_days = t["half_day"]
    slip.unmarked_days = max(employed - sum(t.values()), 0)
    slip.gross_amount, slip.deduction_amount = gross, ded
    slip.net_amount = q(gross - ded)
    db.flush()
    return slip


# ---------------------------------------------------------------- run workflow
def _check_period(period: str) -> tuple[date, date]:
    start, end = finance.month_bounds(period)
    if start > date.today():
        raise HTTPException(422, "Payroll cannot be generated for a future month")
    return start, end


def generate_run(db, campus_id: int, period: str, user_id: int | None, notes: str | None) -> PayrollRun:
    start, end = _check_period(period)
    if db.scalar(select(PayrollRun.id).where(PayrollRun.campus_id == campus_id, PayrollRun.period == period)):
        raise HTTPException(409, f"Payroll for {period} already exists; open it to recalculate")
    run = PayrollRun(campus_id=campus_id, period=period, status="draft", created_by_id=user_id, notes=notes)
    db.add(run)
    db.flush()
    emps = eligible_employees(db, campus_id, start, end)
    if not emps:
        raise HTTPException(422, "No employees are eligible for this month")
    for emp in emps:
        compute_slip(db, run, emp)
    return run


def _require_draft(run: PayrollRun) -> None:
    if run.status != "draft":
        raise HTTPException(409, "Payroll is approved and frozen; reopen it to make changes")


def recalculate_run(db, run: PayrollRun) -> None:
    db.refresh(run, with_for_update=True)
    _require_draft(run)
    start, end = finance.month_bounds(run.period)
    emps = {e.id: e for e in eligible_employees(db, run.campus_id, start, end)}
    slips = {s.employee_id: s for s in db.scalars(select(Payslip).where(Payslip.run_id == run.id))}
    for emp_id, slip in slips.items():
        if emp_id not in emps:
            db.delete(slip)
    db.flush()
    for emp_id, emp in emps.items():
        compute_slip(db, run, emp, slips.get(emp_id))


def update_slip(db, slip: Payslip, *, overtime_hours: Decimal, remarks: str | None,
                manual_lines: list[dict]) -> Payslip:
    run = db.get(PayrollRun, slip.run_id, with_for_update=True, populate_existing=True)
    _require_draft(run)
    slip.overtime_hours = q(overtime_hours)
    slip.remarks = remarks
    for ln in [x for x in slip.lines if x.is_manual]:
        slip.lines.remove(ln)
    for m in manual_lines:
        slip.lines.append(PayslipLine(kind=m["kind"], code="MANUAL", description=m["description"],
                                      amount=q(m["amount"]), is_manual=True))
    db.flush()
    return compute_slip(db, run, db.get(Employee, slip.employee_id), slip)


def _recovery(slip: Payslip) -> Decimal:
    return q(sum((x.amount for x in slip.lines if x.code == "LOAN"), ZERO))


def approve_run(db, run: PayrollRun, user_id: int) -> None:
    db.refresh(run, with_for_update=True)
    _require_draft(run)
    if run.created_by_id == user_id:
        raise HTTPException(409, "Payroll must be approved by someone other than the person who prepared it")
    slips = list(db.scalars(select(Payslip).where(Payslip.run_id == run.id)))
    if not slips:
        raise HTTPException(422, "Payroll has no payslips")
    cat_salary = finance.category(db, run.campus_id, "SALARY").id
    cat_adv = finance.category(db, run.campus_id, "STAFF_ADVANCE").id
    _, end = finance.month_bounds(run.period)
    for slip in slips:
        for ln in [x for x in slip.lines if x.code == "LOAN"]:
            loan = db.get(EmployeeLoan, ln.ref_id, with_for_update=True, populate_existing=True)
            if loan is None or loan.status != "active" or ln.amount > loan.outstanding:
                raise HTTPException(409, f"Loan recovery on {slip.slip_no} is out of date; "
                                         "recalculate the payroll before approving")
            loan.recovered_amount = q(loan.recovered_amount + ln.amount)
            if loan.outstanding <= 0:
                loan.status = "closed"
        rec = _recovery(slip)
        if rec > 0:  # non-cash: part of the salary cost was paid earlier as an advance
            emp = db.get(Employee, slip.employee_id)
            common = dict(campus_id=run.campus_id, source_id=slip.id, entry_date=end, kind="adjustment",
                          account_id=None, party=emp.full_name, reference=slip.slip_no, user_id=user_id)
            finance.post_system(db, source_type="salary_recovery", category_id=cat_salary, amount_out=rec,
                                description=f"Salary {run.period} settled from advance ({slip.slip_no})",
                                **common)
            finance.post_system(db, source_type="advance_recovered", category_id=cat_adv, amount_in=rec,
                                description=f"Advance recovered from salary {run.period} ({slip.slip_no})",
                                **common)
    run.status, run.approved_by_id, run.approved_at = "approved", user_id, datetime.now(UTC)
    db.flush()


def reopen_run(db, run: PayrollRun, user_id: int, reason: str) -> None:
    db.refresh(run, with_for_update=True)
    if run.status != "approved":
        raise HTTPException(409, "Only an approved payroll can be reopened")
    slips = list(db.scalars(select(Payslip).where(Payslip.run_id == run.id)))
    paid = db.scalar(select(func.count()).select_from(SalaryPayment).where(
        SalaryPayment.payslip_id.in_([s.id for s in slips]), SalaryPayment.status == "posted"))
    if paid:
        raise HTTPException(409, "Salaries have already been paid from this payroll; "
                                 "reverse those payments before reopening")
    for slip in slips:
        for ln in [x for x in slip.lines if x.code == "LOAN"]:
            loan = db.get(EmployeeLoan, ln.ref_id, with_for_update=True, populate_existing=True)
            loan.recovered_amount = q(loan.recovered_amount - ln.amount)
            loan.status = "active"
        for src in ("salary_recovery", "advance_recovered"):
            finance.reverse_source(db, run.campus_id, src, slip.id, f"Payroll reopened: {reason}", user_id)
    run.status, run.approved_by_id, run.approved_at = "draft", None, None
    db.flush()


# ---------------------------------------------------------------- salary payments
def pay_slip(db, slip: Payslip, *, amount: Decimal | None, method: str, account_id: int | None,
             paid_on: date, reference: str | None, idempotency_key: str,
             user_id: int | None) -> tuple[SalaryPayment, bool]:
    existing = db.scalar(select(SalaryPayment).where(SalaryPayment.idempotency_key == idempotency_key))
    if existing:
        if existing.payslip_id != slip.id:
            raise HTTPException(409, "Idempotency key already used for a different payment")
        return existing, False
    db.refresh(slip, with_for_update=True)
    run = db.get(PayrollRun, slip.run_id)
    if run.status != "approved":
        raise HTTPException(409, "Payroll must be approved before salaries are paid")
    if paid_on > date.today():
        raise HTTPException(422, "Payment date cannot be in the future")
    amount = q(amount if amount is not None else slip.outstanding)
    if amount <= 0:
        raise HTTPException(409 if slip.outstanding <= 0 else 422,
                            "Nothing is outstanding on this payslip" if slip.outstanding <= 0
                            else "Amount must be greater than zero")
    if amount > slip.outstanding:
        raise HTTPException(422, f"Amount exceeds the outstanding salary of {slip.outstanding:,.2f}")
    acct = finance.get_account(db, slip.campus_id, account_id) if account_id \
        else finance.account_for_method(db, slip.campus_id, method)
    sp = SalaryPayment(campus_id=slip.campus_id, payslip_id=slip.id, amount=amount, method=method,
                       account_id=acct.id, paid_on=paid_on, reference=reference,
                       idempotency_key=idempotency_key, created_by_id=user_id, status="posted")
    db.add(sp)
    db.flush()
    slip.paid_amount = q(slip.paid_amount + amount)
    slip.status = "paid" if slip.paid_amount >= slip.net_amount else "partial"
    emp = db.get(Employee, slip.employee_id)
    finance.post_system(db, campus_id=slip.campus_id, source_type="salary_payment", source_id=sp.id,
                        entry_date=paid_on, kind="expense", account_id=acct.id,
                        category_id=finance.category(db, slip.campus_id, "SALARY").id, amount_out=amount,
                        party=emp.full_name, method=method, reference=reference or slip.slip_no,
                        description=f"Salary {run.period} ({slip.slip_no})", user_id=user_id)
    return sp, True


def reverse_salary_payment(db, sp: SalaryPayment, reason: str, user_id: int | None) -> None:
    slip = db.get(Payslip, sp.payslip_id, with_for_update=True, populate_existing=True)
    db.refresh(sp)
    if sp.status != "posted":
        raise HTTPException(409, "Payment is already reversed")
    sp.status, sp.reversal_reason = "reversed", reason
    slip.paid_amount = q(slip.paid_amount - sp.amount)
    slip.status = "unpaid" if slip.paid_amount <= 0 else "partial"
    finance.reverse_source(db, sp.campus_id, "salary_payment", sp.id, reason, user_id)
    db.flush()


# ---------------------------------------------------------------- loans & advances
def issue_loan(db, *, campus_id: int, emp: Employee, kind: str, amount: Decimal,
               installment: Decimal | None, issued_on: date, account_id: int, reason: str | None,
               idempotency_key: str, user_id: int | None) -> tuple[EmployeeLoan, bool]:
    prior = finance._existing_by_key(db, idempotency_key)
    if prior:
        return db.get(EmployeeLoan, prior.source_id), False
    if emp.status != "active":
        raise HTTPException(422, "Advances and loans can only be given to active employees")
    if issued_on > date.today():
        raise HTTPException(422, "Issue date cannot be in the future")
    amount = q(amount)
    inst = amount if kind == "advance" else q(installment or 0)
    if inst <= 0 or inst > amount:
        raise HTTPException(422, "Monthly installment must be more than zero and not more than the loan")
    acct = finance.get_account(db, campus_id, account_id)
    loan = EmployeeLoan(campus_id=campus_id, employee_id=emp.id, kind=kind, amount=amount,
                        installment_amount=inst, issued_on=issued_on, recovered_amount=ZERO,
                        status="active", reason=reason, account_id=acct.id, created_by_id=user_id,
                        loan_no=f"{'ADV' if kind == 'advance' else 'LN'}-{issued_on.year}-"
                                f"{next_number(db, campus_id, f'loan:{issued_on.year}'):04d}")
    db.add(loan)
    db.flush()
    e = finance.post_system(db, campus_id=campus_id, source_type="staff_advance", source_id=loan.id,
                            entry_date=issued_on, kind="expense", account_id=acct.id,
                            category_id=finance.category(db, campus_id, "STAFF_ADVANCE").id,
                            amount_out=amount, party=emp.full_name,
                            reference=loan.loan_no, description=f"{kind.title()} {loan.loan_no} to {emp.full_name}",
                            user_id=user_id)
    e.idempotency_key = idempotency_key
    db.flush()
    return loan, True


def cancel_loan(db, loan: EmployeeLoan, reason: str, user_id: int | None) -> None:
    db.refresh(loan, with_for_update=True)
    if loan.status != "active" or loan.recovered_amount > 0:
        raise HTTPException(409, "Only an active loan with nothing recovered can be cancelled")
    in_draft = db.scalar(select(func.count()).select_from(PayslipLine).where(
        PayslipLine.code == "LOAN", PayslipLine.ref_id == loan.id))
    if in_draft:
        raise HTTPException(409, "This loan is on a payslip; recalculate that payroll first")
    loan.status = "cancelled"
    loan.reason = f"{loan.reason or ''} [cancelled: {reason}]".strip()
    finance.reverse_source(db, loan.campus_id, "staff_advance", loan.id, reason, user_id)
