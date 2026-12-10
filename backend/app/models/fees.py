"""Fee heads, structures, invoices (vouchers), payments and the student ledger.

Financial integrity rules:
* invoices are unique per (student, period, kind) -> no duplicate generation
* payments carry a unique idempotency key -> no duplicate posting on retries
* a bank / wallet / cheque reference can back only one posted payment per campus
  (partial unique index, so it also holds when two cashiers submit at the same time)
* payments are never edited or deleted; they are reversed (status=reversed)
  with a compensating ledger entry
* the student ledger is append-only; balance = sum(debit) - sum(credit)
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
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import ZERO, CampusMixin, IdMixin, Money, TimestampMixin, utcnow

PAYMENT_METHODS = ("cash", "bank", "easypaisa", "jazzcash", "cheque", "online")
FEE_FREQUENCIES = ("monthly", "one_time", "annual", "exam", "custom")
POSTED_REFERENCE_WHERE = "status = 'posted' AND reference IS NOT NULL AND method <> 'cash'"


class FeeHead(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "fee_heads"
    __table_args__ = (UniqueConstraint("campus_id", "code"),)
    name: Mapped[str] = mapped_column(String(80))
    name_ur: Mapped[str | None] = mapped_column(String(80))
    code: Mapped[str] = mapped_column(String(20))
    frequency: Mapped[str] = mapped_column(String(20), default="monthly")
    discount_applicable: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class FeeStructure(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "fee_structures"
    __table_args__ = (
        UniqueConstraint("session_id", "class_id", "fee_head_id"),
        CheckConstraint("amount >= 0", name="amount_non_negative"),
    )
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"), index=True)
    fee_head_id: Mapped[int] = mapped_column(ForeignKey("fee_heads.id", ondelete="RESTRICT"))
    amount: Mapped[Decimal] = mapped_column(Money)

    fee_head: Mapped[FeeHead] = relationship(lazy="joined")


class StudentFeeOverride(IdMixin, TimestampMixin, Base):
    """Individual fee structure: replaces the class amount for one student."""

    __tablename__ = "student_fee_overrides"
    __table_args__ = (
        UniqueConstraint("student_id", "session_id", "fee_head_id"),
        CheckConstraint("amount >= 0", name="amount_non_negative"),
    )
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"))
    fee_head_id: Mapped[int] = mapped_column(ForeignKey("fee_heads.id", ondelete="RESTRICT"))
    amount: Mapped[Decimal] = mapped_column(Money)
    reason: Mapped[str | None] = mapped_column(String(200))


class FeeInvoice(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "fee_invoices"
    __table_args__ = (
        UniqueConstraint("campus_id", "invoice_no"),
        UniqueConstraint("student_id", "period", "kind"),
        CheckConstraint("net_amount >= 0", name="net_non_negative"),
        CheckConstraint("paid_amount >= 0", name="paid_non_negative"),
    )
    invoice_no: Mapped[str] = mapped_column(String(30))
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="RESTRICT"), index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    section_id: Mapped[int | None] = mapped_column(ForeignKey("sections.id"))
    period: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM
    kind: Mapped[str] = mapped_column(String(20), default="monthly")  # monthly|admission|custom
    issue_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    gross_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    discount_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    fine_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    net_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    paid_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    status: Mapped[str] = mapped_column(String(12), default="unpaid", index=True)
    # unpaid | partial | paid | cancelled
    cancelled_reason: Mapped[str | None] = mapped_column(String(200))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    items: Mapped[list[FeeInvoiceItem]] = relationship(
        back_populates="invoice", lazy="selectin", cascade="all, delete-orphan"
    )

    @property
    def balance(self) -> Decimal:
        if self.status == "cancelled":
            return ZERO
        return (self.net_amount + self.fine_amount - self.paid_amount).quantize(Decimal("0.01"))


class FeeInvoiceItem(IdMixin, Base):
    __tablename__ = "fee_invoice_items"
    invoice_id: Mapped[int] = mapped_column(ForeignKey("fee_invoices.id", ondelete="CASCADE"), index=True)
    fee_head_id: Mapped[int | None] = mapped_column(ForeignKey("fee_heads.id", ondelete="RESTRICT"))
    description: Mapped[str] = mapped_column(String(150))
    amount: Mapped[Decimal] = mapped_column(Money)
    discount: Mapped[Decimal] = mapped_column(Money, default=ZERO)

    invoice: Mapped[FeeInvoice] = relationship(back_populates="items")


class FeePayment(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "fee_payments"
    __table_args__ = (
        UniqueConstraint("campus_id", "receipt_no"),
        UniqueConstraint("idempotency_key"),
        CheckConstraint("amount > 0", name="amount_positive"),
        Index("uq_fee_payments_posted_reference", "campus_id", "method", "reference", unique=True,
              postgresql_where=text(POSTED_REFERENCE_WHERE), sqlite_where=text(POSTED_REFERENCE_WHERE)),
    )
    receipt_no: Mapped[str] = mapped_column(String(30))
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="RESTRICT"), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    method: Mapped[str] = mapped_column(String(15))
    reference: Mapped[str | None] = mapped_column(String(100))  # bank / wallet transaction id
    paid_on: Mapped[date] = mapped_column(Date, index=True)
    received_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="posted", index=True)  # posted|reversed
    remarks: Mapped[str | None] = mapped_column(String(200))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reversal_reason: Mapped[str | None] = mapped_column(String(200))

    allocations: Mapped[list[FeePaymentAllocation]] = relationship(
        back_populates="payment", lazy="selectin"
    )


class FeePaymentAllocation(IdMixin, Base):
    """Where a payment went: a voucher, or (for advance credit paid back) a refund."""

    __tablename__ = "fee_payment_allocations"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("(invoice_id IS NULL) <> (refund_id IS NULL)", name="one_target"),
    )
    payment_id: Mapped[int] = mapped_column(ForeignKey("fee_payments.id", ondelete="RESTRICT"), index=True)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("fee_invoices.id", ondelete="RESTRICT"),
                                                   index=True)
    refund_id: Mapped[int | None] = mapped_column(ForeignKey("fee_refunds.id", ondelete="RESTRICT"),
                                                  index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    payment: Mapped[FeePayment] = relationship(back_populates="allocations")


class FeeRefund(IdMixin, TimestampMixin, CampusMixin, Base):
    """Money paid back to a family out of their advance (unallocated) credit."""

    __tablename__ = "fee_refunds"
    __table_args__ = (
        UniqueConstraint("campus_id", "refund_no"),
        UniqueConstraint("idempotency_key"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )
    refund_no: Mapped[str] = mapped_column(String(30))
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="RESTRICT"), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    method: Mapped[str] = mapped_column(String(15))
    reference: Mapped[str | None] = mapped_column(String(100))
    refunded_on: Mapped[date] = mapped_column(Date, index=True)
    reason: Mapped[str] = mapped_column(String(200))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class FeeInstallment(IdMixin, Base):
    """Optional installment plan for one voucher; amounts add up to the voucher total."""

    __tablename__ = "fee_installments"
    __table_args__ = (
        UniqueConstraint("invoice_id", "seq"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )
    invoice_id: Mapped[int] = mapped_column(ForeignKey("fee_invoices.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    due_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Money)


class StudentLedgerEntry(IdMixin, CampusMixin, Base):
    """Append-only account of everything a student owes and pays."""

    __tablename__ = "student_ledger"
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="RESTRICT"), index=True)
    entry_date: Mapped[date] = mapped_column(Date, index=True)
    entry_type: Mapped[str] = mapped_column(String(20))
    # invoice | fine | payment | payment_reversal | invoice_cancel | refund | adjustment
    description: Mapped[str] = mapped_column(String(200))
    debit: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    credit: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("fee_invoices.id", ondelete="RESTRICT"))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("fee_payments.id", ondelete="RESTRICT"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
