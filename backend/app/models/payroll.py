"""Payroll: salary structure, advances & loans, bonus schemes, monthly runs and payslips.

Workflow: generate run (draft) -> adjust -> approve (by someone other than the preparer)
-> pay (fully or partially; outstanding salary is net - paid). Approved payslips are frozen;
a run can be reopened only while nothing has been paid from it.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import ZERO, CampusMixin, IdMixin, Money, TimestampMixin

Percent = Numeric(6, 2)
BONUS_METRICS = ("manual", "teacher_attendance")
BONUS_FORMULAS = ("step", "linear")
BONUS_AMOUNT_TYPES = ("fixed", "percent_of_basic")
BONUS_APPLIES_TO = ("teaching", "non_teaching", "all")


class SalaryComponent(IdMixin, TimestampMixin, CampusMixin, Base):
    """Recurring monthly allowance or deduction for one employee (on top of basic salary)."""

    __tablename__ = "salary_components"
    __table_args__ = (CheckConstraint("amount >= 0", name="amount_nonneg"),)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(10))  # allowance | deduction
    amount: Mapped[Decimal] = mapped_column(Money)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class EmployeeLoan(IdMixin, TimestampMixin, CampusMixin, Base):
    """Salary advance (recovered in full from the next salary) or loan (monthly installments)."""

    __tablename__ = "employee_loans"
    __table_args__ = (
        UniqueConstraint("campus_id", "loan_no"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("installment_amount > 0", name="installment_positive"),
        CheckConstraint("recovered_amount >= 0 AND recovered_amount <= amount", name="recovered_range"),
    )
    loan_no: Mapped[str] = mapped_column(String(30))
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # advance | loan
    amount: Mapped[Decimal] = mapped_column(Money)
    installment_amount: Mapped[Decimal] = mapped_column(Money)
    issued_on: Mapped[date] = mapped_column(Date)
    recovered_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    status: Mapped[str] = mapped_column(String(10), default="active", index=True)  # active|closed
    reason: Mapped[str | None] = mapped_column(String(200))
    account_id: Mapped[int] = mapped_column(ForeignKey("finance_accounts.id", ondelete="RESTRICT"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    @property
    def outstanding(self) -> Decimal:
        return self.amount - self.recovered_amount


class BonusScheme(IdMixin, TimestampMixin, CampusMixin, Base):
    """Performance bonus. Score (0-100%) comes from `metric`; tiers say what each level pays.

    formula "step":   amount of the highest tier reached.
    formula "linear": amount of the highest tier reached x score / 100.
    amount_type "percent_of_basic": tier amount is a % of the employee's basic salary.
    """

    __tablename__ = "bonus_schemes"
    __table_args__ = (UniqueConstraint("campus_id", "name"),)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(80), default="Academic results")
    metric: Mapped[str] = mapped_column(String(25), default="manual")
    applies_to: Mapped[str] = mapped_column(String(15), default="teaching")
    formula: Mapped[str] = mapped_column(String(10), default="step")
    amount_type: Mapped[str] = mapped_column(String(20), default="percent_of_basic")
    min_service_months: Mapped[int] = mapped_column(Integer, default=0)
    min_attendance_percent: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str | None] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    tiers: Mapped[list[BonusTier]] = relationship(
        back_populates="scheme", cascade="all, delete-orphan", order_by="BonusTier.threshold_percent",
        lazy="selectin")


class BonusTier(IdMixin, Base):
    __tablename__ = "bonus_tiers"
    __table_args__ = (
        UniqueConstraint("scheme_id", "threshold_percent"),
        CheckConstraint("threshold_percent > 0 AND threshold_percent <= 100", name="threshold_range"),
        CheckConstraint("amount >= 0", name="amount_nonneg"),
    )
    scheme_id: Mapped[int] = mapped_column(ForeignKey("bonus_schemes.id", ondelete="CASCADE"), index=True)
    threshold_percent: Mapped[Decimal] = mapped_column(Percent)
    amount: Mapped[Decimal] = mapped_column(Money)

    scheme: Mapped[BonusScheme] = relationship(back_populates="tiers")


class PerformanceScore(IdMixin, TimestampMixin, CampusMixin, Base):
    """Score entered by the principal for a manual-metric scheme (e.g. a class's result %)."""

    __tablename__ = "performance_scores"
    __table_args__ = (
        UniqueConstraint("scheme_id", "employee_id", "period"),
        CheckConstraint("score >= 0 AND score <= 100", name="score_range"),
    )
    scheme_id: Mapped[int] = mapped_column(ForeignKey("bonus_schemes.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    period: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM payroll month it pays in
    score: Mapped[Decimal] = mapped_column(Percent)
    remarks: Mapped[str | None] = mapped_column(String(200))
    entered_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PayrollRun(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "payroll_runs"
    __table_args__ = (UniqueConstraint("campus_id", "period"),)
    period: Mapped[str] = mapped_column(String(7))
    status: Mapped[str] = mapped_column(String(10), default="draft", index=True)  # draft|approved
    notes: Mapped[str | None] = mapped_column(String(300))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    payslips: Mapped[list[Payslip]] = relationship(back_populates="run", order_by="Payslip.id")


class Payslip(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "payslips"
    __table_args__ = (
        UniqueConstraint("run_id", "employee_id"),
        UniqueConstraint("campus_id", "slip_no"),
        CheckConstraint("net_amount >= 0", name="net_nonneg"),
        CheckConstraint("paid_amount >= 0 AND paid_amount <= net_amount", name="paid_range"),
    )
    run_id: Mapped[int] = mapped_column(ForeignKey("payroll_runs.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), index=True)
    slip_no: Mapped[str] = mapped_column(String(30))
    designation: Mapped[str | None] = mapped_column(String(80))
    basic_salary: Mapped[Decimal] = mapped_column(Money)
    days_in_period: Mapped[int] = mapped_column(Integer)
    employed_days: Mapped[int] = mapped_column(Integer)
    present_days: Mapped[Decimal] = mapped_column(Numeric(5, 1), default=0)
    absent_days: Mapped[int] = mapped_column(Integer, default=0)
    leave_days: Mapped[int] = mapped_column(Integer, default=0)
    late_days: Mapped[int] = mapped_column(Integer, default=0)
    half_days: Mapped[int] = mapped_column(Integer, default=0)
    unmarked_days: Mapped[int] = mapped_column(Integer, default=0)
    overtime_hours: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=0)
    gross_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    deduction_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    net_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    paid_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    status: Mapped[str] = mapped_column(String(10), default="unpaid")  # unpaid|partial|paid
    remarks: Mapped[str | None] = mapped_column(String(300))

    run: Mapped[PayrollRun] = relationship(back_populates="payslips")
    lines: Mapped[list[PayslipLine]] = relationship(
        back_populates="payslip", cascade="all, delete-orphan", order_by="PayslipLine.id", lazy="selectin")

    @property
    def outstanding(self) -> Decimal:
        return self.net_amount - self.paid_amount


class PayslipLine(IdMixin, Base):
    __tablename__ = "payslip_lines"
    __table_args__ = (CheckConstraint("amount >= 0", name="amount_nonneg"),)
    payslip_id: Mapped[int] = mapped_column(ForeignKey("payslips.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # earning | deduction
    code: Mapped[str] = mapped_column(String(20))  # BASIC ALLOW OT BONUS ABSENT LATE COMP LOAN MANUAL
    description: Mapped[str] = mapped_column(String(150))
    amount: Mapped[Decimal] = mapped_column(Money)
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False)
    ref_id: Mapped[int | None] = mapped_column()  # loan id (LOAN) / scheme id (BONUS)

    payslip: Mapped[Payslip] = relationship(back_populates="lines")


class SalaryPayment(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "salary_payments"
    __table_args__ = (
        UniqueConstraint("idempotency_key"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )
    payslip_id: Mapped[int] = mapped_column(ForeignKey("payslips.id", ondelete="RESTRICT"), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    method: Mapped[str] = mapped_column(String(15))
    account_id: Mapped[int] = mapped_column(ForeignKey("finance_accounts.id", ondelete="RESTRICT"))
    paid_on: Mapped[date] = mapped_column(Date, index=True)
    reference: Mapped[str | None] = mapped_column(String(100))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted|reversed
    reversal_reason: Mapped[str | None] = mapped_column(String(200))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
