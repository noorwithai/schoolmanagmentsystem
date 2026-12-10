"""Payroll: salary structure, loans/advances, bonus schemes & scores, monthly runs,
payslips and salary payments. Permission module: payroll.*"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import Ctx, require
from app.models import (
    BonusScheme,
    BonusTier,
    Employee,
    EmployeeLoan,
    MoneyAccount,
    PayrollRun,
    Payslip,
    PerformanceScore,
    SalaryComponent,
    SalaryPayment,
    SchoolProfile,
    User,
)
from app.models.fees import PAYMENT_METHODS
from app.models.payroll import BONUS_AMOUNT_TYPES, BONUS_APPLIES_TO, BONUS_FORMULAS, BONUS_METRICS
from app.services import export
from app.services import payroll as svc
from app.services.common import apply_changes, audit_ctx
from app.services.fees import q

router = APIRouter(prefix="/payroll", tags=["payroll"])
PERIOD = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
KEY = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def _d(v) -> str:
    return str(q(v))


def _employee(ctx: Ctx, employee_id: int) -> Employee:
    e = ctx.db.get(Employee, employee_id)
    if e is None or e.campus_id != ctx.campus_id or e.deleted_at is not None:
        raise HTTPException(404, "Employee not found")
    return e


# ---------------------------------------------------------------- settings
class PayrollSettingsIn(BaseModel):
    payroll_days_basis: int = Field(ge=0, le=31)
    late_marks_per_deduction: int = Field(ge=0, le=31)
    overtime_rate_per_hour: int = Field(ge=0, le=100_000)

    @field_validator("payroll_days_basis")
    @classmethod
    def _basis(cls, v: int) -> int:
        if v not in (0, 26, 30, 31) and not 20 <= v <= 31:
            raise ValueError("Use 0 (days in the month) or a fixed number between 20 and 31")
        return v


def _profile(ctx: Ctx) -> SchoolProfile:
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    if p is None:
        raise HTTPException(404, "School profile not found")
    return p


@router.get("/settings")
def get_settings_(ctx: Ctx = Depends(require("payroll.view"))):
    p = _profile(ctx)
    return {"payroll_days_basis": p.payroll_days_basis, "late_marks_per_deduction": p.late_marks_per_deduction,
            "overtime_rate_per_hour": p.overtime_rate_per_hour}


@router.put("/settings")
def put_settings(body: PayrollSettingsIn, ctx: Ctx = Depends(require("payroll.approve"))):
    p = _profile(ctx)
    diff = apply_changes(p, body.model_dump())
    audit_ctx(ctx, "update", "payroll_settings", p.id, "Updated payroll policy", diff)
    ctx.db.commit()
    return get_settings_(ctx)


# ---------------------------------------------------------------- salary structure
class ComponentIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    kind: str = Field(pattern="^(allowance|deduction)$")
    amount: Decimal = Field(ge=0, le=10_000_000)
    is_active: bool = True


class StructureIn(BaseModel):
    basic_salary: Decimal = Field(ge=0, le=10_000_000)
    components: list[ComponentIn] = []


def _structure(ctx: Ctx, emp: Employee) -> dict:
    comps = ctx.db.scalars(select(SalaryComponent).where(SalaryComponent.employee_id == emp.id)
                           .order_by(SalaryComponent.id)).all()
    allow = sum((c.amount for c in comps if c.is_active and c.kind == "allowance"), Decimal("0"))
    ded = sum((c.amount for c in comps if c.is_active and c.kind == "deduction"), Decimal("0"))
    return {"employee_id": emp.id, "employee_no": emp.employee_no, "full_name": emp.full_name,
            "designation": emp.designation, "employee_type": emp.employee_type, "status": emp.status,
            "basic_salary": _d(emp.basic_salary),
            "components": [{"id": c.id, "name": c.name, "kind": c.kind, "amount": _d(c.amount),
                            "is_active": c.is_active} for c in comps],
            "monthly_gross": _d(emp.basic_salary + allow), "monthly_net_before_attendance":
                _d(emp.basic_salary + allow - ded)}


@router.get("/structures")
def list_structures(ctx: Ctx = Depends(require("payroll.view"))):
    emps = ctx.db.scalars(select(Employee).where(Employee.campus_id == ctx.campus_id,
                                                 Employee.deleted_at.is_(None))
                          .order_by(Employee.status, Employee.employee_no)).all()
    return [_structure(ctx, e) for e in emps]


@router.put("/structures/{employee_id}")
def set_structure(employee_id: int, body: StructureIn, ctx: Ctx = Depends(require("payroll.edit"))):
    emp = _employee(ctx, employee_id)
    before = _structure(ctx, emp)
    emp.basic_salary = q(body.basic_salary)
    for c in ctx.db.scalars(select(SalaryComponent).where(SalaryComponent.employee_id == emp.id)):
        ctx.db.delete(c)
    ctx.db.flush()
    for c in body.components:
        ctx.db.add(SalaryComponent(campus_id=ctx.campus_id, employee_id=emp.id, name=c.name, kind=c.kind,
                                   amount=q(c.amount), is_active=c.is_active))
    ctx.db.flush()
    after = _structure(ctx, emp)
    audit_ctx(ctx, "update", "salary_structure", emp.id, f"Salary structure of {emp.full_name}",
              {"monthly_gross": [before["monthly_gross"], after["monthly_gross"]],
               "components": [len(before["components"]), len(after["components"])]})
    ctx.db.commit()
    return after


# ---------------------------------------------------------------- loans & advances
class LoanIn(BaseModel):
    employee_id: int
    kind: str = Field(pattern="^(advance|loan)$")
    amount: Decimal = Field(gt=0, le=10_000_000)
    installment_amount: Decimal | None = Field(default=None, gt=0)
    issued_on: date = Field(default_factory=date.today)
    account_id: int
    reason: str | None = Field(default=None, max_length=200)
    idempotency_key: str = KEY


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


def _loan_out(ln: EmployeeLoan, names: dict) -> dict:
    return {"id": ln.id, "loan_no": ln.loan_no, "employee_id": ln.employee_id,
            "employee_name": names.get(ln.employee_id), "kind": ln.kind, "amount": _d(ln.amount),
            "installment_amount": _d(ln.installment_amount), "issued_on": ln.issued_on,
            "recovered_amount": _d(ln.recovered_amount), "outstanding": _d(ln.outstanding),
            "status": ln.status, "reason": ln.reason}


def _names(ctx: Ctx) -> dict:
    return dict(ctx.db.execute(select(Employee.id, Employee.full_name)
                               .where(Employee.campus_id == ctx.campus_id)).all())


@router.get("/loans")
def list_loans(status: str | None = None, employee_id: int | None = None,
               ctx: Ctx = Depends(require("payroll.view"))):
    stmt = select(EmployeeLoan).where(EmployeeLoan.campus_id == ctx.campus_id)
    if status:
        stmt = stmt.where(EmployeeLoan.status == status)
    if employee_id:
        stmt = stmt.where(EmployeeLoan.employee_id == employee_id)
    names = _names(ctx)
    return [_loan_out(x, names) for x in ctx.db.scalars(stmt.order_by(EmployeeLoan.id.desc()))]


@router.post("/loans", status_code=201)
def create_loan(body: LoanIn, ctx: Ctx = Depends(require("payroll.create"))):
    emp = _employee(ctx, body.employee_id)
    loan, created = svc.issue_loan(
        ctx.db, campus_id=ctx.campus_id, emp=emp, kind=body.kind, amount=body.amount,
        installment=body.installment_amount, issued_on=body.issued_on, account_id=body.account_id,
        reason=body.reason, idempotency_key=body.idempotency_key, user_id=ctx.user.id)
    if created:
        audit_ctx(ctx, "create", "employee_loan", loan.id,
                  f"{loan.kind.title()} {loan.loan_no} of {loan.amount} to {emp.full_name}")
    ctx.db.commit()
    return {**_loan_out(loan, _names(ctx)), "duplicate": not created}


@router.post("/loans/{loan_id}/cancel")
def cancel_loan(loan_id: int, body: ReasonIn, ctx: Ctx = Depends(require("payroll.approve"))):
    loan = ctx.db.get(EmployeeLoan, loan_id)
    if loan is None or loan.campus_id != ctx.campus_id:
        raise HTTPException(404, "Loan not found")
    svc.cancel_loan(ctx.db, loan, body.reason, ctx.user.id)
    audit_ctx(ctx, "cancel", "employee_loan", loan.id, f"Cancelled {loan.loan_no}: {body.reason}")
    ctx.db.commit()
    return _loan_out(loan, _names(ctx))


# ---------------------------------------------------------------- bonus schemes
class TierIn(BaseModel):
    threshold_percent: Decimal = Field(gt=0, le=100)
    amount: Decimal = Field(ge=0, le=10_000_000)


class SchemeIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    category: str = Field(min_length=2, max_length=80)
    metric: str = Field(pattern="^(" + "|".join(BONUS_METRICS) + ")$")
    applies_to: str = Field(pattern="^(" + "|".join(BONUS_APPLIES_TO) + ")$")
    formula: str = Field(pattern="^(" + "|".join(BONUS_FORMULAS) + ")$")
    amount_type: str = Field(pattern="^(" + "|".join(BONUS_AMOUNT_TYPES) + ")$")
    min_service_months: int = Field(default=0, ge=0, le=600)
    min_attendance_percent: int = Field(default=0, ge=0, le=100)
    description: str | None = Field(default=None, max_length=300)
    is_active: bool = True
    tiers: list[TierIn] = Field(min_length=1, max_length=10)

    @field_validator("tiers")
    @classmethod
    def _tiers(cls, v: list[TierIn]) -> list[TierIn]:
        th = [t.threshold_percent for t in v]
        if len(set(th)) != len(th):
            raise ValueError("Each tier needs a different threshold")
        return sorted(v, key=lambda t: t.threshold_percent)


def _scheme_out(s: BonusScheme) -> dict:
    return {"id": s.id, "name": s.name, "category": s.category, "metric": s.metric,
            "applies_to": s.applies_to, "formula": s.formula, "amount_type": s.amount_type,
            "min_service_months": s.min_service_months, "min_attendance_percent": s.min_attendance_percent,
            "description": s.description, "is_active": s.is_active,
            "tiers": [{"threshold_percent": str(t.threshold_percent), "amount": _d(t.amount)} for t in s.tiers]}


def _scheme(ctx: Ctx, scheme_id: int) -> BonusScheme:
    s = ctx.db.get(BonusScheme, scheme_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Bonus scheme not found")
    return s


@router.get("/bonus-schemes")
def list_schemes(ctx: Ctx = Depends(require("payroll.view"))):
    return [_scheme_out(s) for s in ctx.db.scalars(select(BonusScheme).where(
        BonusScheme.campus_id == ctx.campus_id).order_by(BonusScheme.id))]


@router.post("/bonus-schemes", status_code=201)
def create_scheme(body: SchemeIn, ctx: Ctx = Depends(require("payroll.edit"))):
    data = body.model_dump(exclude={"tiers"})
    s = BonusScheme(campus_id=ctx.campus_id, **data)
    s.tiers = [BonusTier(threshold_percent=t.threshold_percent, amount=q(t.amount)) for t in body.tiers]
    ctx.db.add(s)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A bonus scheme with this name already exists") from None
    audit_ctx(ctx, "create", "bonus_scheme", s.id, f"Created bonus scheme {s.name}",
              {"tiers": [None, [f"{t.threshold_percent}%={t.amount}" for t in body.tiers]]})
    ctx.db.commit()
    return _scheme_out(s)


@router.put("/bonus-schemes/{scheme_id}")
def update_scheme(scheme_id: int, body: SchemeIn, ctx: Ctx = Depends(require("payroll.edit"))):
    s = _scheme(ctx, scheme_id)
    old_tiers = [f"{t.threshold_percent}%={t.amount}" for t in s.tiers]
    diff = apply_changes(s, body.model_dump(exclude={"tiers"}))
    s.tiers.clear()
    ctx.db.flush()
    s.tiers.extend(BonusTier(threshold_percent=t.threshold_percent, amount=q(t.amount)) for t in body.tiers)
    diff["tiers"] = [old_tiers, [f"{t.threshold_percent}%={t.amount}" for t in body.tiers]]
    audit_ctx(ctx, "update", "bonus_scheme", s.id, f"Updated bonus scheme {s.name}", diff)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A bonus scheme with this name already exists") from None
    return _scheme_out(s)


class ScoreIn(BaseModel):
    employee_id: int
    score: Decimal | None = Field(default=None, ge=0, le=100)  # None removes the score
    remarks: str | None = Field(default=None, max_length=200)


class ScoresIn(BaseModel):
    period: str = PERIOD
    scores: list[ScoreIn]


@router.get("/bonus-schemes/{scheme_id}/scores")
def get_scores(scheme_id: int, period: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
               ctx: Ctx = Depends(require("payroll.view"))):
    s = _scheme(ctx, scheme_id)
    have = {p.employee_id: p for p in ctx.db.scalars(select(PerformanceScore).where(
        PerformanceScore.scheme_id == s.id, PerformanceScore.period == period))}
    start, end = svc.finance.month_bounds(period)
    out = []
    for e in svc.eligible_employees(ctx.db, ctx.campus_id, start, end):
        if s.applies_to != "all" and e.employee_type != s.applies_to:
            continue
        p = have.get(e.id)
        t = svc.attendance_tally(ctx.db, e.id, start, end)
        att = svc.attendance_percent(t)
        b = svc.bonus_for(ctx.db, s, e, period, end, t)
        out.append({"employee_id": e.id, "employee_no": e.employee_no, "full_name": e.full_name,
                    "designation": e.designation, "score": str(p.score) if p else None,
                    "remarks": p.remarks if p else None,
                    "attendance_percent": str(att) if att is not None else None,
                    "service_months": svc.months_of_service(e.joining_date, end),
                    "bonus": _d(b[0]) if b else "0.00", "explanation": b[1] if b else None})
    return {"scheme": _scheme_out(s), "period": period, "employees": out}


@router.put("/bonus-schemes/{scheme_id}/scores")
def put_scores(scheme_id: int, body: ScoresIn, ctx: Ctx = Depends(require("payroll.edit"))):
    s = _scheme(ctx, scheme_id)
    if s.metric != "manual":
        raise HTTPException(422, "This scheme calculates scores automatically from attendance")
    locked = ctx.db.scalar(select(PayrollRun.id).where(PayrollRun.campus_id == ctx.campus_id,
                                                       PayrollRun.period == body.period,
                                                       PayrollRun.status == "approved"))
    if locked:
        raise HTTPException(409, f"Payroll for {body.period} is approved; reopen it to change scores")
    changed = 0
    for row in body.scores:
        _employee(ctx, row.employee_id)
        p = ctx.db.scalar(select(PerformanceScore).where(PerformanceScore.scheme_id == s.id,
                                                         PerformanceScore.employee_id == row.employee_id,
                                                         PerformanceScore.period == body.period))
        if row.score is None:
            if p:
                ctx.db.delete(p)
                changed += 1
            continue
        if p is None:
            ctx.db.add(PerformanceScore(campus_id=ctx.campus_id, scheme_id=s.id, employee_id=row.employee_id,
                                        period=body.period, score=row.score, remarks=row.remarks,
                                        entered_by_id=ctx.user.id))
            changed += 1
        elif p.score != row.score or p.remarks != row.remarks:
            p.score, p.remarks, p.entered_by_id = row.score, row.remarks, ctx.user.id
            changed += 1
    audit_ctx(ctx, "update", "performance_score", s.id, f"{changed} score(s) for {s.name} ({body.period})")
    ctx.db.commit()
    return get_scores(scheme_id, body.period, ctx)


# ---------------------------------------------------------------- runs
class RunIn(BaseModel):
    period: str = PERIOD
    notes: str | None = Field(default=None, max_length=300)


def _run_out(ctx: Ctx, run: PayrollRun, with_slips: bool = False) -> dict:
    slips = ctx.db.scalars(select(Payslip).where(Payslip.run_id == run.id).order_by(Payslip.slip_no)).all()
    users = dict(ctx.db.execute(select(User.id, User.full_name).where(
        User.id.in_([x for x in (run.created_by_id, run.approved_by_id) if x]))).all()) if (
        run.created_by_id or run.approved_by_id) else {}
    tot = {k: _d(sum((getattr(s, f) for s in slips), Decimal("0"))) for k, f in
           (("gross", "gross_amount"), ("deductions", "deduction_amount"), ("net", "net_amount"),
            ("paid", "paid_amount"))}
    out = {"id": run.id, "period": run.period, "status": run.status, "notes": run.notes,
           "created_by_id": run.created_by_id, "created_by": users.get(run.created_by_id),
           "approved_by": users.get(run.approved_by_id), "approved_at": run.approved_at,
           "employees": len(slips), "totals": {**tot, "outstanding": _d(Decimal(tot["net"]) - Decimal(tot["paid"]))}}
    if with_slips:
        names = _names(ctx)
        out["payslips"] = [_slip_out(s, names) for s in slips]
    return out


def _slip_out(s: Payslip, names: dict) -> dict:
    return {"id": s.id, "slip_no": s.slip_no, "employee_id": s.employee_id,
            "employee_name": names.get(s.employee_id), "designation": s.designation,
            "basic_salary": _d(s.basic_salary), "days_in_period": s.days_in_period,
            "employed_days": s.employed_days, "present_days": str(s.present_days),
            "absent_days": s.absent_days, "leave_days": s.leave_days, "late_days": s.late_days,
            "half_days": s.half_days, "unmarked_days": s.unmarked_days,
            "overtime_hours": str(s.overtime_hours), "gross_amount": _d(s.gross_amount),
            "deduction_amount": _d(s.deduction_amount), "net_amount": _d(s.net_amount),
            "paid_amount": _d(s.paid_amount), "outstanding": _d(s.outstanding), "status": s.status,
            "remarks": s.remarks,
            "lines": [{"kind": x.kind, "code": x.code, "description": x.description, "amount": _d(x.amount),
                       "is_manual": bool(x.is_manual)} for x in s.lines]}


def _run(ctx: Ctx, run_id: int) -> PayrollRun:
    r = ctx.db.get(PayrollRun, run_id)
    if r is None or r.campus_id != ctx.campus_id:
        raise HTTPException(404, "Payroll not found")
    return r


@router.get("/runs")
def list_runs(ctx: Ctx = Depends(require("payroll.view"))):
    return [_run_out(ctx, r) for r in ctx.db.scalars(select(PayrollRun).where(
        PayrollRun.campus_id == ctx.campus_id).order_by(PayrollRun.period.desc()))]


@router.post("/runs", status_code=201)
def create_run(body: RunIn, ctx: Ctx = Depends(require("payroll.create"))):
    run = svc.generate_run(ctx.db, ctx.campus_id, body.period, ctx.user.id, body.notes)
    audit_ctx(ctx, "generate", "payroll_run", run.id, f"Generated payroll {run.period}")
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, f"Payroll for {body.period} already exists") from None
    return _run_out(ctx, run, with_slips=True)


@router.get("/runs/{run_id}")
def get_run(run_id: int, ctx: Ctx = Depends(require("payroll.view"))):
    return _run_out(ctx, _run(ctx, run_id), with_slips=True)


@router.post("/runs/{run_id}/recalculate")
def recalculate(run_id: int, ctx: Ctx = Depends(require("payroll.edit"))):
    run = _run(ctx, run_id)
    svc.recalculate_run(ctx.db, run)
    audit_ctx(ctx, "recalculate", "payroll_run", run.id, f"Recalculated payroll {run.period}")
    ctx.db.commit()
    return _run_out(ctx, run, with_slips=True)


@router.post("/runs/{run_id}/approve")
def approve(run_id: int, ctx: Ctx = Depends(require("payroll.approve"))):
    run = _run(ctx, run_id)
    svc.approve_run(ctx.db, run, ctx.user.id)
    audit_ctx(ctx, "approve", "payroll_run", run.id, f"Approved payroll {run.period}")
    ctx.db.commit()
    return _run_out(ctx, run, with_slips=True)


@router.post("/runs/{run_id}/reopen")
def reopen(run_id: int, body: ReasonIn, ctx: Ctx = Depends(require("payroll.approve"))):
    run = _run(ctx, run_id)
    svc.reopen_run(ctx.db, run, ctx.user.id, body.reason)
    audit_ctx(ctx, "reopen", "payroll_run", run.id, f"Reopened payroll {run.period}: {body.reason}")
    ctx.db.commit()
    return _run_out(ctx, run, with_slips=True)


@router.delete("/runs/{run_id}")
def delete_run(run_id: int, ctx: Ctx = Depends(require("payroll.edit"))):
    run = _run(ctx, run_id)
    ctx.db.refresh(run, with_for_update=True)
    if run.status != "draft":
        raise HTTPException(409, "Only a draft payroll can be discarded")
    for s in ctx.db.scalars(select(Payslip).where(Payslip.run_id == run.id)):
        ctx.db.delete(s)
    ctx.db.delete(run)
    audit_ctx(ctx, "delete", "payroll_run", run_id, f"Discarded draft payroll {run.period}")
    ctx.db.commit()
    return {"ok": True}


@router.get("/runs/{run_id}/export")
def export_run(run_id: int, ctx: Ctx = Depends(require("payroll.export"))):
    run = _run(ctx, run_id)
    data = _run_out(ctx, run, with_slips=True)
    wb = export.workbook()
    rows = [[s["slip_no"], s["employee_name"], s["designation"], Decimal(s["basic_salary"]),
             Decimal(s["present_days"]), s["absent_days"], s["late_days"],
             Decimal(s["gross_amount"]), Decimal(s["deduction_amount"]), Decimal(s["net_amount"]),
             Decimal(s["paid_amount"]), Decimal(s["outstanding"]), s["status"]] for s in data["payslips"]]
    t = data["totals"]
    export.add_sheet(wb, f"Payroll {run.period}", ["Slip", "Employee", "Designation", "Basic", "Present",
                                                  "Absent", "Late", "Gross", "Deductions", "Net", "Paid",
                                                  "Outstanding", "Status"], rows,
                     subtitle=f"Status: {run.status}", money_cols={3, 7, 8, 9, 10, 11},
                     total_row=["Total", "", "", None, None, None, None, Decimal(t["gross"]),
                                Decimal(t["deductions"]), Decimal(t["net"]), Decimal(t["paid"]),
                                Decimal(t["outstanding"]), ""])
    detail = [[s["slip_no"], s["employee_name"], ln["kind"], ln["description"], Decimal(ln["amount"])]
              for s in data["payslips"] for ln in s["lines"]]
    export.add_sheet(wb, "Payslip lines", ["Slip", "Employee", "Type", "Description", "Amount"], detail,
                     money_cols={4})
    audit_ctx(ctx, "export", "payroll_run", run.id, f"Exported payroll {run.period}")
    ctx.db.commit()
    return export.xlsx_response(wb, f"payroll_{run.period}.xlsx")


# ---------------------------------------------------------------- payslips
class ManualLineIn(BaseModel):
    kind: str = Field(pattern="^(earning|deduction)$")
    description: str = Field(min_length=2, max_length=150)
    amount: Decimal = Field(gt=0, le=10_000_000)


class SlipIn(BaseModel):
    overtime_hours: Decimal = Field(default=Decimal("0"), ge=0, le=300)
    remarks: str | None = Field(default=None, max_length=300)
    manual_lines: list[ManualLineIn] = Field(default=[], max_length=20)


def _slip(ctx: Ctx, slip_id: int) -> Payslip:
    s = ctx.db.get(Payslip, slip_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Payslip not found")
    return s


@router.put("/payslips/{slip_id}")
def update_slip(slip_id: int, body: SlipIn, ctx: Ctx = Depends(require("payroll.edit"))):
    s = _slip(ctx, slip_id)
    s = svc.update_slip(ctx.db, s, overtime_hours=body.overtime_hours, remarks=body.remarks,
                        manual_lines=[m.model_dump() for m in body.manual_lines])
    audit_ctx(ctx, "update", "payslip", s.id, f"Adjusted {s.slip_no}",
              {"overtime_hours": [None, str(body.overtime_hours)],
               "manual_lines": [None, [f"{m.kind}:{m.description}={m.amount}" for m in body.manual_lines]]})
    ctx.db.commit()
    return _slip_out(s, _names(ctx))


@router.get("/payslips/{slip_id}/pdf")
def payslip_pdf(slip_id: int, ctx: Ctx = Depends(require("payroll.print"))):
    from app.services.finance_pdf import payslip_pdf as render
    s = _slip(ctx, slip_id)
    return Response(render(ctx.db, s), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{s.slip_no}.pdf"'})


@router.get("/employees/{employee_id}/history")
def employee_history(employee_id: int, ctx: Ctx = Depends(require("payroll.view"))):
    emp = _employee(ctx, employee_id)
    slips = ctx.db.execute(select(Payslip, PayrollRun.period, PayrollRun.status)
                           .join(PayrollRun, PayrollRun.id == Payslip.run_id)
                           .where(Payslip.employee_id == emp.id).order_by(PayrollRun.period.desc())).all()
    pays = ctx.db.scalars(select(SalaryPayment).where(SalaryPayment.payslip_id.in_([s.id for s, _, _ in slips]))
                          .order_by(SalaryPayment.paid_on.desc())).all() if slips else []
    period_of = {s.id: p for s, p, _ in slips}
    return {"employee": _structure(ctx, emp),
            "payslips": [{"id": s.id, "slip_no": s.slip_no, "period": p, "run_status": st,
                          "net_amount": _d(s.net_amount), "paid_amount": _d(s.paid_amount),
                          "outstanding": _d(s.outstanding), "status": s.status} for s, p, st in slips],
            "payments": [{"id": x.id, "period": period_of.get(x.payslip_id), "amount": _d(x.amount),
                          "method": x.method, "paid_on": x.paid_on, "reference": x.reference,
                          "status": x.status} for x in pays],
            "loans": list_loans(None, emp.id, ctx)}


# ---------------------------------------------------------------- salary payments
class SalaryPayIn(BaseModel):
    payslip_id: int
    amount: Decimal | None = Field(default=None, gt=0, le=10_000_000)  # default: full outstanding
    method: str = Field(default="cash", pattern="^(" + "|".join(PAYMENT_METHODS) + ")$")
    account_id: int | None = None
    paid_on: date = Field(default_factory=date.today)
    reference: str | None = Field(default=None, max_length=100)
    idempotency_key: str = KEY


class BulkPayIn(BaseModel):
    run_id: int
    method: str = Field(default="cash", pattern="^(" + "|".join(PAYMENT_METHODS) + ")$")
    account_id: int | None = None
    paid_on: date = Field(default_factory=date.today)
    # shorter than KEY: "-<payslip id>" is appended per payslip
    idempotency_key: str = Field(min_length=8, max_length=48, pattern=r"^[A-Za-z0-9_-]+$")


def _pay_out(x: SalaryPayment) -> dict:
    return {"id": x.id, "payslip_id": x.payslip_id, "amount": _d(x.amount), "method": x.method,
            "account_id": x.account_id, "paid_on": x.paid_on, "reference": x.reference,
            "status": x.status, "reversal_reason": x.reversal_reason}


@router.post("/payments", status_code=201)
def pay(body: SalaryPayIn, ctx: Ctx = Depends(require("payroll.create"))):
    s = _slip(ctx, body.payslip_id)
    sp, created = svc.pay_slip(ctx.db, s, amount=body.amount, method=body.method, account_id=body.account_id,
                               paid_on=body.paid_on, reference=body.reference,
                               idempotency_key=body.idempotency_key, user_id=ctx.user.id)
    if created:
        audit_ctx(ctx, "create", "salary_payment", sp.id, f"Paid {sp.amount} on {s.slip_no} ({sp.method})")
    ctx.db.commit()
    return {**_pay_out(sp), "duplicate": not created, "payslip": _slip_out(s, _names(ctx))}


@router.post("/payments/bulk", status_code=201)
def pay_all(body: BulkPayIn, ctx: Ctx = Depends(require("payroll.create"))):
    """Pay every outstanding payslip of an approved payroll in full, in one transaction."""
    run = _run(ctx, body.run_id)
    paid, total = 0, Decimal("0")
    for s in ctx.db.scalars(select(Payslip).where(Payslip.run_id == run.id).order_by(Payslip.id)):
        if s.outstanding <= 0:
            continue
        sp, created = svc.pay_slip(ctx.db, s, amount=None, method=body.method, account_id=body.account_id,
                                   paid_on=body.paid_on, reference=None,
                                   idempotency_key=f"{body.idempotency_key}-{s.id}", user_id=ctx.user.id)
        if created:
            paid += 1
            total += sp.amount
    audit_ctx(ctx, "create", "salary_payment", run.id, f"Paid {paid} salaries ({total}) for {run.period}")
    ctx.db.commit()
    return {"paid": paid, "total": _d(total), "run": _run_out(ctx, run)}


@router.get("/payments")
def list_payments(run_id: int | None = None, ctx: Ctx = Depends(require("payroll.view"))):
    stmt = select(SalaryPayment).where(SalaryPayment.campus_id == ctx.campus_id)
    if run_id:
        stmt = stmt.join(Payslip, Payslip.id == SalaryPayment.payslip_id).where(Payslip.run_id == run_id)
    return [_pay_out(x) for x in ctx.db.scalars(stmt.order_by(SalaryPayment.id.desc()).limit(500))]


@router.post("/payments/{payment_id}/reverse")
def reverse_payment(payment_id: int, body: ReasonIn, ctx: Ctx = Depends(require("payroll.approve"))):
    sp = ctx.db.get(SalaryPayment, payment_id)
    if sp is None or sp.campus_id != ctx.campus_id:
        raise HTTPException(404, "Payment not found")
    svc.reverse_salary_payment(ctx.db, sp, body.reason, ctx.user.id)
    audit_ctx(ctx, "reverse", "salary_payment", sp.id, f"Reversed salary payment {sp.id}: {body.reason}")
    ctx.db.commit()
    return _pay_out(sp)


@router.get("/accounts")
def payment_accounts(ctx: Ctx = Depends(require("payroll.view"))):
    """Money accounts salaries can be paid from (payroll staff may lack finance.view)."""
    return [{"id": a.id, "name": a.name, "account_type": a.account_type} for a in ctx.db.scalars(
        select(MoneyAccount).where(MoneyAccount.campus_id == ctx.campus_id, MoneyAccount.is_active.is_(True))
        .order_by(MoneyAccount.id))]


@router.get("/summary")
def payroll_summary(ctx: Ctx = Depends(require("payroll.view"))):
    outstanding = ctx.db.scalar(select(func.coalesce(func.sum(Payslip.net_amount - Payslip.paid_amount), 0))
                                .join(PayrollRun, PayrollRun.id == Payslip.run_id)
                                .where(Payslip.campus_id == ctx.campus_id, PayrollRun.status == "approved"))
    loans = ctx.db.scalar(select(func.coalesce(func.sum(EmployeeLoan.amount - EmployeeLoan.recovered_amount), 0))
                          .where(EmployeeLoan.campus_id == ctx.campus_id, EmployeeLoan.status == "active"))
    drafts = ctx.db.scalar(select(func.count()).select_from(PayrollRun).where(
        PayrollRun.campus_id == ctx.campus_id, PayrollRun.status == "draft"))
    return {"outstanding_salaries": _d(outstanding), "loans_outstanding": _d(loans), "draft_runs": drafts}
