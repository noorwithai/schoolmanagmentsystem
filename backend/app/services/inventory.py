"""Inventory rules: every stock change goes through ``move`` (row-locked, never below zero,
weighted-average cost) and paid purchases are posted to accounts once."""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import select

from app.models.inventory import (
    DEFAULT_INVENTORY_CATEGORIES,
    MOVEMENT_REASONS,
    InventoryCategory,
    InventoryItem,
    StockMovement,
)
from app.services import finance
from app.services.common import next_number
from app.services.fees import q

QTY = Decimal("0.01")


def qty(v) -> Decimal:
    return Decimal(str(v)).quantize(QTY, ROUND_HALF_UP)


def ensure_defaults(db, campus_id: int) -> None:
    if db.scalar(select(InventoryCategory.id).where(InventoryCategory.campus_id == campus_id).limit(1)) is None:
        db.add_all(InventoryCategory(campus_id=campus_id, name=n) for n in DEFAULT_INVENTORY_CATEGORIES)
        db.flush()


def next_code(db, campus_id: int) -> str:
    while True:
        code = f"ITM-{next_number(db, campus_id, 'inventory:item'):04d}"
        if db.scalar(select(InventoryItem.id).where(InventoryItem.campus_id == campus_id,
                                                    InventoryItem.code == code)) is None:
            return code


def move(db, item: InventoryItem, *, reason: str, quantity: Decimal, on_date: date, user_id: int | None,
         unit_cost: Decimal | None = None, supplier: str | None = None, reference: str | None = None,
         issued_to_type: str | None = None, employee_id: int | None = None, section_id: int | None = None,
         issued_to: str | None = None, notes: str | None = None, account_id: int | None = None,
         category_id: int | None = None) -> StockMovement:
    """Record one stock movement. `quantity` is positive; the reason decides the direction, except
    for a stock count (``count``) where `quantity` is the counted balance."""
    if reason not in MOVEMENT_REASONS:
        raise HTTPException(422, "Unknown movement type")
    if account_id is not None and (reason != "purchase" or unit_cost is None or unit_cost <= 0):
        raise HTTPException(422, "Only a purchase with a unit cost can be paid from an account")
    item =db.scalar(select(InventoryItem).where(InventoryItem.id == item.id).with_for_update())
    if not item.is_active:
        raise HTTPException(422, f"{item.name} is inactive")
    quantity = qty(quantity)
    if reason == "count":
        if quantity < 0:
            raise HTTPException(422, "The counted quantity cannot be negative")
        delta = quantity - item.quantity
        if delta == 0:
            raise HTTPException(422, f"The count matches the book balance ({item.quantity} {item.unit}); nothing to adjust")
    else:
        if quantity <= 0:
            raise HTTPException(422, "The quantity must be more than zero")
        delta = quantity * MOVEMENT_REASONS[reason]
    new_balance = item.quantity + delta
    if new_balance < 0:
        raise HTTPException(409, f"Only {item.quantity} {item.unit} of {item.name} in stock")
    if delta > 0 and unit_cost is not None:
        # weighted average cost of what is on hand after receiving
        value = item.quantity * item.avg_cost + delta * q(unit_cost)
        item.avg_cost = q(value / new_balance)
    cost = q(unit_cost) if unit_cost is not None else (item.avg_cost if delta < 0 else None)
    m =StockMovement(campus_id=item.campus_id, item_id=item.id, on_date=on_date, reason=reason, quantity=delta,
                      balance_after=new_balance, unit_cost=cost, supplier=supplier, reference=reference,
                      issued_to_type=issued_to_type, employee_id=employee_id, section_id=section_id,
                      issued_to=issued_to, notes=notes, account_id=account_id, created_by_id=user_id,
                      movement_no=f"SM-{on_date.year}-{next_number(db, item.campus_id, f'inventory:move:{on_date.year}'):05d}")
    item.quantity = new_balance
    db.add(m)
    db.flush()
    if account_id is not None:
        acct = finance.get_account(db, item.campus_id, account_id)
        cat = finance.module_expense_category(db, item.campus_id, category_id, "STATIONERY")
        finance.post_system(db, campus_id=item.campus_id, source_type="inventory_purchase", source_id=m.id,
                            entry_date=on_date, kind="expense", account_id=acct.id, category_id=cat.id,
                            amount_out=q(delta * q(unit_cost)), party=supplier, reference=reference or m.movement_no,
                            description=f"Stock purchase {m.movement_no}: {delta.normalize():f} {item.unit} {item.name}",
                            user_id=user_id)
    return m
