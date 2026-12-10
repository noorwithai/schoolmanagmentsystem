"""Accounts & finance: money accounts, categories, cashbook entries and payable bills.

Integrity rules:
* every money movement is ONE row (two for a transfer) in `finance_entries`;
* fee payments, refunds, salary payments and advances are posted automatically by their
  modules with (source_type, source_id); a partial unique index allows only one *posted*
  entry per source, so nothing can be counted twice;
* entries are never edited or deleted: a correction is a dated reversing entry
  (source_type="reversal", source_id=<original id>) and the original is flagged "reversed",
  so statements for past months never change;
* reserved system categories (fee income, salaries, staff advances) cannot be used manually.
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
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import ZERO, CampusMixin, IdMixin, Money, TimestampMixin

MONEY_ACCOUNT_TYPES = ("cash", "petty_cash", "bank", "wallet")
CATEGORY_TYPES = ("income", "expense", "balance")  # balance = not part of income/expenditure
ENTRY_KINDS = ("income", "expense", "transfer", "adjustment")
SOURCE_UNIQUE_WHERE = "status = 'posted' AND source_id IS NOT NULL"

# Reserved categories created for every campus; only the system posts to them.
SYSTEM_CATEGORIES = {
    "FEE_INCOME": ("Fee income", "income"),
    "SALARY": ("Salaries & wages", "expense"),
    "STAFF_ADVANCE": ("Staff advances & loans", "balance"),
    "LIBRARY_FINE": ("Library fines", "income"),
}
DEFAULT_CATEGORIES = [
    ("OTHER_INCOME", "Other income", "income"),
    ("DONATION", "Donations & grants", "income"),
    ("CANTEEN", "Canteen income", "income"),
    ("UTILITIES", "Utilities (electricity, gas, water)", "expense"),
    ("RENT", "Building rent", "expense"),
    ("MAINT", "Repairs & maintenance", "expense"),
    ("STATIONERY", "Stationery & printing", "expense"),
    ("TRANSPORT_EXP", "Transport & fuel", "expense"),
    ("EVENTS", "Events & functions", "expense"),
    ("INTERNET", "Telephone & internet", "expense"),
    ("CLEANING", "Cleaning & sanitation", "expense"),
    ("MISC_EXP", "Miscellaneous expenses", "expense"),
    ("CAPITAL", "Owner capital / drawings", "balance"),
]
DEFAULT_ACCOUNTS = [
    ("CASH", "Cash in hand", "cash", "cash"),
    ("PETTY", "Petty cash", "petty_cash", ""),
    ("BANK", "School bank account", "bank", "bank,cheque,online"),
    ("WALLET", "Mobile wallet (Easypaisa / JazzCash)", "wallet", "easypaisa,jazzcash"),
]


class MoneyAccount(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "finance_accounts"
    __table_args__ = (UniqueConstraint("campus_id", "code"),)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(120))
    account_type: Mapped[str] = mapped_column(String(15))
    bank_name: Mapped[str | None] = mapped_column(String(120))
    account_number: Mapped[str | None] = mapped_column(String(50))
    opening_balance: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    # comma-separated payment methods whose receipts / payments land in this account
    receives_methods: Mapped[str] = mapped_column(String(100), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class FinanceCategory(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "finance_categories"
    __table_args__ = (UniqueConstraint("campus_id", "code"),)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(120))
    name_ur: Mapped[str | None] = mapped_column(String(120))
    category_type: Mapped[str] = mapped_column(String(10))
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class FinanceBill(IdMixin, TimestampMixin, CampusMixin, Base):
    """Accounts payable: a supplier bill, paid by one or more expense entries."""

    __tablename__ = "finance_bills"
    __table_args__ = (
        UniqueConstraint("campus_id", "bill_no"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("paid_amount >= 0", name="paid_nonneg"),
    )
    bill_no: Mapped[str] = mapped_column(String(30))
    vendor: Mapped[str] = mapped_column(String(150), index=True)
    vendor_reference: Mapped[str | None] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(300))
    category_id: Mapped[int] = mapped_column(ForeignKey("finance_categories.id", ondelete="RESTRICT"))
    bill_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    paid_amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    status: Mapped[str] = mapped_column(String(10), default="unpaid", index=True)
    # unpaid | partial | paid | cancelled
    cancelled_reason: Mapped[str | None] = mapped_column(String(200))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    @property
    def balance(self) -> Decimal:
        return ZERO if self.status == "cancelled" else self.amount - self.paid_amount


class FinanceEntry(IdMixin, TimestampMixin, CampusMixin, Base):
    """One line of the cashbook. amount_in / amount_out are relative to `account_id`.
    account_id is NULL only for non-cash adjustments (e.g. advance recovered from salary)."""

    __tablename__ = "finance_entries"
    __table_args__ = (
        CheckConstraint("amount_in >= 0 AND amount_out >= 0", name="amounts_nonneg"),
        CheckConstraint("(amount_in > 0 AND amount_out = 0) OR (amount_out > 0 AND amount_in = 0)",
                        name="one_direction"),
        CheckConstraint("account_id IS NOT NULL OR kind = 'adjustment'", name="cash_needs_account"),
        UniqueConstraint("idempotency_key"),
        Index("uq_finance_entries_posted_source", "campus_id", "source_type", "source_id", unique=True,
              postgresql_where=text(SOURCE_UNIQUE_WHERE), sqlite_where=text(SOURCE_UNIQUE_WHERE)),
    )
    voucher_no: Mapped[str] = mapped_column(String(30), index=True)
    entry_date: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("finance_accounts.id", ondelete="RESTRICT"),
                                                   index=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("finance_categories.id", ondelete="RESTRICT"), index=True)
    amount_in: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    amount_out: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    party: Mapped[str | None] = mapped_column(String(150))
    method: Mapped[str | None] = mapped_column(String(15))
    reference: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(300))
    source_type: Mapped[str] = mapped_column(String(30), default="manual", index=True)
    source_id: Mapped[int | None] = mapped_column()
    transfer_group: Mapped[str | None] = mapped_column(String(36), index=True)
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("finance_bills.id", ondelete="RESTRICT"),
                                                index=True)
    status: Mapped[str] = mapped_column(String(10), default="posted", index=True)  # posted|reversed
    reversal_reason: Mapped[str | None] = mapped_column(String(200))
    idempotency_key: Mapped[str | None] = mapped_column(String(70))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
