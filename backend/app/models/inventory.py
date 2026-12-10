"""Inventory: stock items with a running balance and an append-only movement ledger.

* ``InventoryItem.quantity`` is updated only by ``services.inventory.move`` under a row lock,
  and a CHECK keeps it from going below zero, so two people issuing the last ream at the same
  time cannot both succeed.
* Every movement stores the balance after it; movements are never edited or deleted. A wrong
  entry is corrected by an opposite adjustment.
* Value uses the weighted-average cost of stock received.
* A purchase paid from a money account is posted to accounts once (source ``inventory_purchase``).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import CampusMixin, IdMixin, Money, TimestampMixin

Qty = Numeric(12, 2)
UNITS = ("pcs", "box", "pack", "ream", "dozen", "set", "kg", "litre", "metre", "roll", "bottle", "pair")
# reason -> direction (+1 in, -1 out, 0 either way)
MOVEMENT_REASONS = {
    "opening": 1, "purchase": 1, "donation": 1, "returned": 1,
    "issue": -1, "damaged": -1, "lost": -1, "disposed": -1,
    "count": 0,
}
ISSUE_TARGETS = ("employee", "section", "department", "other")
DEFAULT_INVENTORY_CATEGORIES = ("Stationery", "Cleaning supplies", "Furniture", "Sports equipment",
                                "Science lab", "Computer & IT", "Uniform & books (for sale)", "Kitchen & canteen")


class InventoryCategory(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "inventory_categories"
    __table_args__ = (UniqueConstraint("campus_id", "name"),)
    name: Mapped[str] = mapped_column(String(80))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class InventoryItem(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        UniqueConstraint("campus_id", "code"),
        CheckConstraint("quantity >= 0", name="quantity_nonneg"),
        CheckConstraint("reorder_level >= 0", name="reorder_nonneg"),
        CheckConstraint("avg_cost >= 0", name="cost_nonneg"),
    )
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(150), index=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("inventory_categories.id", ondelete="SET NULL"),
                                                    index=True)
    unit: Mapped[str] = mapped_column(String(10), default="pcs")
    location: Mapped[str | None] = mapped_column(String(80))
    reorder_level: Mapped[Decimal] = mapped_column(Qty, default=Decimal("0"))
    quantity: Mapped[Decimal] = mapped_column(Qty, default=Decimal("0"))
    avg_cost: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    description: Mapped[str | None] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    category: Mapped[InventoryCategory | None] = relationship()


class StockMovement(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "inventory_movements"
    __table_args__ = (
        UniqueConstraint("campus_id", "movement_no"),
        CheckConstraint("quantity <> 0", name="quantity_nonzero"),
        CheckConstraint("balance_after >= 0", name="balance_nonneg"),
        CheckConstraint("unit_cost IS NULL OR unit_cost >= 0", name="cost_nonneg"),
    )
    movement_no: Mapped[str] = mapped_column(String(30))
    item_id: Mapped[int] = mapped_column(ForeignKey("inventory_items.id", ondelete="RESTRICT"), index=True)
    on_date: Mapped[date] = mapped_column(Date, index=True)
    reason: Mapped[str] = mapped_column(String(10), index=True)
    quantity: Mapped[Decimal] = mapped_column(Qty)  # signed: + received, - issued/written off
    balance_after: Mapped[Decimal] = mapped_column(Qty)
    unit_cost: Mapped[Decimal | None] = mapped_column(Money)
    supplier: Mapped[str | None] = mapped_column(String(120))
    reference: Mapped[str | None] = mapped_column(String(80))
    issued_to_type: Mapped[str | None] = mapped_column(String(12))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), index=True)
    section_id: Mapped[int | None] = mapped_column(ForeignKey("sections.id", ondelete="RESTRICT"))
    issued_to: Mapped[str | None] = mapped_column(String(150))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("finance_accounts.id", ondelete="RESTRICT"))
    notes: Mapped[str | None] = mapped_column(String(300))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    item: Mapped[InventoryItem] = relationship()
