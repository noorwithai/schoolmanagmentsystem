"""Inventory: categories, stock items, stock in / issue / write-off / stock count, the stock
ledger, low-stock alerts, valuation, a printable stock-count sheet and Excel exports."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Table, TableStyle
from sqlalchemy import func, or_, select

from app.api.deps import Ctx, require
from app.models import Employee, Section
from app.models.inventory import (
    ISSUE_TARGETS,
    MOVEMENT_REASONS,
    UNITS,
    InventoryCategory,
    InventoryItem,
    StockMovement,
)
from app.services import export
from app.services import inventory as svc
from app.services.common import apply_changes, audit_ctx, paginate
from app.services.fees import q
from app.services.pdf import SMALL, build, letterhead, signature_row

router = APIRouter(prefix="/inventory", tags=["inventory"])
GRID = colors.HexColor("#cbd5e1")
HEAD = colors.HexColor("#e2f3f1")


def _s(v) -> str | None:
    return None if v is None else str(v)


def _low(i: InventoryItem) -> bool:
    return i.reorder_level > 0 and i.quantity <= i.reorder_level


@router.get("/summary")
def summary(ctx: Ctx = Depends(require("inventory.view"))):
    items = ctx.db.scalars(select(InventoryItem).where(InventoryItem.campus_id == ctx.campus_id,
                                                       InventoryItem.is_active.is_(True))).all()
    month = date.today().replace(day=1)
    moves = dict(ctx.db.execute(select(StockMovement.reason, func.count()).where(
        StockMovement.campus_id == ctx.campus_id, StockMovement.on_date >= month).group_by(StockMovement.reason)).all())
    return {"items": len(items), "low_stock": sum(1 for i in items if _low(i)),
            "out_of_stock": sum(1 for i in items if i.quantity == 0),
            "stock_value": str(q(sum((i.quantity * i.avg_cost for i in items), Decimal(0)))),
            "movements_this_month": moves}


# ---------------------------------------------------------------- categories
class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    is_active: bool = True


@router.get("/categories")
def list_categories(ctx: Ctx = Depends(require("inventory.view"))):
    svc.ensure_defaults(ctx.db, ctx.campus_id)
    counts = dict(ctx.db.execute(select(InventoryItem.category_id, func.count()).where(
        InventoryItem.campus_id == ctx.campus_id).group_by(InventoryItem.category_id)).all())
    rows = ctx.db.scalars(select(InventoryCategory).where(InventoryCategory.campus_id == ctx.campus_id)
                          .order_by(InventoryCategory.name)).all()
    ctx.db.commit()
    return [{"id": c.id, "name": c.name, "is_active": c.is_active, "items": counts.get(c.id, 0)} for c in rows]


def _category(ctx: Ctx, cat_id: int) -> InventoryCategory:
    c = ctx.db.get(InventoryCategory, cat_id)
    if c is None or c.campus_id != ctx.campus_id:
        raise HTTPException(404, "Category not found")
    return c


def _unique_cat(ctx: Ctx, name: str, exclude: int | None = None) -> None:
    hit = ctx.db.scalar(select(InventoryCategory.id).where(InventoryCategory.campus_id == ctx.campus_id,
                                                           func.lower(InventoryCategory.name) == name.lower()))
    if hit and hit != exclude:
        raise HTTPException(409, f"A category named '{name}' already exists")


@router.post("/categories", status_code=201)
def create_category(body: CategoryIn, ctx: Ctx = Depends(require("inventory.edit"))):
    _unique_cat(ctx, body.name.strip())
    c = InventoryCategory(campus_id=ctx.campus_id, name=body.name.strip(), is_active=body.is_active)
    ctx.db.add(c)
    ctx.db.flush()
    audit_ctx(ctx, "create", "inventory_category", c.id, f"Inventory category {c.name}")
    ctx.db.commit()
    return {"id": c.id}


@router.put("/categories/{cat_id}")
def update_category(cat_id: int, body: CategoryIn, ctx: Ctx = Depends(require("inventory.edit"))):
    c = _category(ctx, cat_id)
    _unique_cat(ctx, body.name.strip(), c.id)
    diff = apply_changes(c, {"name": body.name.strip(), "is_active": body.is_active})
    audit_ctx(ctx, "update", "inventory_category", c.id, f"Inventory category {c.name}", diff)
    ctx.db.commit()
    return {"id": c.id}


# ---------------------------------------------------------------- items
class ItemIn(BaseModel):
    code: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9\-/_.]{0,29}$")
    name: str = Field(min_length=2, max_length=150)
    category_id: int | None = None
    unit: str = "pcs"
    location: str | None = Field(default=None, max_length=80)
    reorder_level: Decimal = Field(default=Decimal(0), ge=0, le=1_000_000)
    description: str | None = Field(default=None, max_length=300)
    is_active: bool = True

    @model_validator(mode="after")
    def _check(self):
        if self.unit not in UNITS:
            raise ValueError("Unknown unit")
        return self


class NewItemIn(ItemIn):
    opening_quantity: Decimal = Field(default=Decimal(0), ge=0, le=10_000_000)
    opening_unit_cost: Decimal | None = Field(default=None, ge=0, le=100_000_000)


def _item(ctx: Ctx, item_id: int) -> InventoryItem:
    i = ctx.db.get(InventoryItem, item_id)
    if i is None or i.campus_id != ctx.campus_id:
        raise HTTPException(404, "Item not found")
    return i


def _item_out(i: InventoryItem) -> dict:
    return {"id": i.id, "code": i.code, "name": i.name, "category_id": i.category_id,
            "category": i.category.name if i.category else None, "unit": i.unit, "location": i.location,
            "reorder_level": _s(i.reorder_level), "quantity": _s(i.quantity), "avg_cost": _s(i.avg_cost),
            "value": _s(q(i.quantity * i.avg_cost)), "low": _low(i), "description": i.description, "is_active": i.is_active}


def _check_item(ctx: Ctx, body: ItemIn, exclude: int | None = None) -> None:
    if body.category_id:
        _category(ctx, body.category_id)
    if body.code:
        hit = ctx.db.scalar(select(InventoryItem.id).where(InventoryItem.campus_id == ctx.campus_id,
                                                           func.lower(InventoryItem.code) == body.code.lower()))
        if hit and hit != exclude:
            raise HTTPException(409, f"Item code {body.code} is already used")


@router.get("/items")
def list_items(search: str | None = None, category_id: int | None = None, low: bool = False,
               include_inactive: bool = False, page: int = 1, page_size: int = 100,
               ctx: Ctx = Depends(require("inventory.view"))):
    text = (search or "").strip()
    stmt = select(InventoryItem).where(InventoryItem.campus_id == ctx.campus_id)
    if not include_inactive:
        stmt = stmt.where(InventoryItem.is_active.is_(True))
    if category_id:
        stmt = stmt.where(InventoryItem.category_id == category_id)
    if text:
        like = f"%{text}%"
        stmt = stmt.where(or_(InventoryItem.name.ilike(like), InventoryItem.code.ilike(like),
                              InventoryItem.location.ilike(like)))
    if low:
        stmt = stmt.where(InventoryItem.reorder_level > 0, InventoryItem.quantity <= InventoryItem.reorder_level)
    rows, total = paginate(ctx.db, stmt.order_by(InventoryItem.name), page, page_size)
    return {"items": [_item_out(i) for i in rows], "total": total, "units": UNITS}


@router.post("/items", status_code=201)
def create_item(body: NewItemIn, ctx: Ctx = Depends(require("inventory.create"))):
    _check_item(ctx, body)
    data = body.model_dump(exclude={"opening_quantity", "opening_unit_cost"})
    data.update(name=body.name.strip(), code=body.code or svc.next_code(ctx.db, ctx.campus_id))
    i = InventoryItem(campus_id=ctx.campus_id, quantity=Decimal(0), avg_cost=Decimal(0), **data)
    ctx.db.add(i)
    ctx.db.flush()
    if body.opening_quantity > 0:
        svc.move(ctx.db, i, reason="opening", quantity=body.opening_quantity, on_date=date.today(),
                 unit_cost=body.opening_unit_cost, user_id=ctx.user.id, notes="Opening stock")
    audit_ctx(ctx, "create", "inventory_item", i.id, f"Item {i.code} {i.name}, opening {i.quantity} {i.unit}")
    ctx.db.commit()
    ctx.db.refresh(i)
    return _item_out(i)


@router.get("/items/{item_id}")
def get_item(item_id: int, page: int = 1, ctx: Ctx = Depends(require("inventory.view"))):
    i = _item(ctx, item_id)
    rows, total = paginate(ctx.db, select(StockMovement).where(StockMovement.item_id == i.id)
                           .order_by(StockMovement.on_date.desc(), StockMovement.id.desc()), page, 50)
    return {**_item_out(i), "movements": [_move_out(ctx, m) for m in rows], "movements_total": total}


@router.put("/items/{item_id}")
def update_item(item_id: int, body: ItemIn, ctx: Ctx = Depends(require("inventory.edit"))):
    i = _item(ctx, item_id)
    _check_item(ctx, body, i.id)
    data = {**body.model_dump(), "name": body.name.strip(), "code": body.code or i.code}
    if not body.is_active and i.quantity > 0:
        raise HTTPException(409, f"{i.quantity} {i.unit} are still in stock; issue or write them off first")
    diff = apply_changes(i, data)
    audit_ctx(ctx, "update", "inventory_item", i.id, f"Item {i.code} {i.name}", diff)
    ctx.db.commit()
    return _item_out(i)


# ---------------------------------------------------------------- movements
def _move_out(ctx: Ctx, m: StockMovement) -> dict:
    who = None
    if m.employee_id:
        e = ctx.db.get(Employee, m.employee_id)
        who = e.full_name if e else None
    elif m.section_id:
        s = ctx.db.get(Section, m.section_id)
        who = s.label if s else None
    who = who or m.issued_to
    return {"id": m.id, "movement_no": m.movement_no, "item_id": m.item_id, "item": m.item.name, "unit": m.item.unit,
            "on_date": m.on_date, "reason": m.reason, "quantity": _s(m.quantity), "balance_after": _s(m.balance_after),
            "unit_cost": _s(m.unit_cost), "value": _s(q(abs(m.quantity) * m.unit_cost)) if m.unit_cost is not None else None,
            "supplier": m.supplier, "reference": m.reference, "issued_to_type": m.issued_to_type, "issued_to": who,
            "employee_id": m.employee_id, "section_id": m.section_id, "notes": m.notes, "paid": m.account_id is not None}


class MovementIn(BaseModel):
    item_id: int
    reason: str
    quantity: Decimal = Field(ge=0, le=10_000_000)
    on_date: date | None = None
    unit_cost: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    supplier: str | None = Field(default=None, max_length=120)
    reference: str | None = Field(default=None, max_length=80)
    issued_to_type: str | None = None
    employee_id: int | None = None
    section_id: int | None = None
    issued_to: str | None = Field(default=None, max_length=150)
    notes: str | None = Field(default=None, max_length=300)
    account_id: int | None = None
    category_id: int | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.reason not in MOVEMENT_REASONS or self.reason == "opening":
            raise ValueError("Unknown movement type")
        if self.reason == "issue":
            if self.issued_to_type not in ISSUE_TARGETS:
                raise ValueError("Say who the stock is issued to")
            if self.issued_to_type == "employee" and not self.employee_id:
                raise ValueError("Choose the staff member")
            if self.issued_to_type == "section" and not self.section_id:
                raise ValueError("Choose the class")
            if self.issued_to_type in ("department", "other") and not (self.issued_to or "").strip():
                raise ValueError("Write who receives the stock")
        else:
            self.issued_to_type = self.employee_id = self.section_id = None
        if self.reason in ("damaged", "lost", "disposed", "count") and not (self.notes or "").strip():
            raise ValueError("Give a reason in the notes for a write-off or stock-count adjustment")
        return self


@router.get("/movements")
def list_movements(item_id: int | None = None, reason: str | None = None, date_from: date | None = None,
                   date_to: date | None = None, employee_id: int | None = None, page: int = 1, page_size: int = 50,
                   ctx: Ctx = Depends(require("inventory.view"))):
    stmt = select(StockMovement).where(StockMovement.campus_id == ctx.campus_id)
    if item_id:
        stmt = stmt.where(StockMovement.item_id == item_id)
    if reason:
        stmt = stmt.where(StockMovement.reason == reason)
    if date_from:
        stmt = stmt.where(StockMovement.on_date >= date_from)
    if date_to:
        stmt = stmt.where(StockMovement.on_date <= date_to)
    if employee_id:
        stmt = stmt.where(StockMovement.employee_id == employee_id)
    rows, total = paginate(ctx.db, stmt.order_by(StockMovement.on_date.desc(), StockMovement.id.desc()), page, page_size)
    return {"items": [_move_out(ctx, m) for m in rows], "total": total, "reasons": list(MOVEMENT_REASONS)}


@router.post("/movements", status_code=201)
def create_movement(body: MovementIn, ctx: Ctx = Depends(require("inventory.create"))):
    i = _item(ctx, body.item_id)
    on = body.on_date or date.today()
    if on > date.today():
        raise HTTPException(422, "The date cannot be in the future")
    if body.employee_id:
        e = ctx.db.get(Employee, body.employee_id)
        if e is None or e.campus_id != ctx.campus_id:
            raise HTTPException(404, "Staff member not found")
    if body.section_id:
        s = ctx.db.get(Section, body.section_id)
        if s is None or s.campus_id != ctx.campus_id:
            raise HTTPException(404, "Class not found")
    if body.account_id and not ctx.has("finance.create"):
        raise HTTPException(403, "Paying for a purchase from a school account needs accounts (finance) permission")
    m = svc.move(ctx.db, i, reason=body.reason, quantity=body.quantity, on_date=on, user_id=ctx.user.id,
                 unit_cost=body.unit_cost, supplier=(body.supplier or "").strip() or None,
                 reference=(body.reference or "").strip() or None, issued_to_type=body.issued_to_type,
                 employee_id=body.employee_id, section_id=body.section_id,
                 issued_to=(body.issued_to or "").strip() or None, notes=(body.notes or "").strip() or None,
                 account_id=body.account_id, category_id=body.category_id)
    audit_ctx(ctx, "create", "stock_movement", m.id,
              f"{m.movement_no} {m.reason}: {m.quantity} {i.unit} {i.name} (balance {m.balance_after})")
    ctx.db.commit()
    return _move_out(ctx, m)


# ---------------------------------------------------------------- printouts & exports
def _active_items(ctx: Ctx, category_id: int | None) -> list[InventoryItem]:
    stmt = select(InventoryItem).where(InventoryItem.campus_id == ctx.campus_id, InventoryItem.is_active.is_(True))
    if category_id:
        stmt = stmt.where(InventoryItem.category_id == category_id)
    return list(ctx.db.scalars(stmt.order_by(InventoryItem.category_id, InventoryItem.name)))


@router.get("/count-sheet.pdf")
def count_sheet(category_id: int | None = None, ctx: Ctx = Depends(require("inventory.print"))):
    width = A4[0] - 20 * mm
    flow = letterhead(ctx.db, ctx.campus_id, f"Stock count sheet – {date.today():%d-%m-%Y}", width)
    rows = [["#", "Code", "Item", "Category", "Location", "Unit", "On record", "Counted", "Difference"]]
    for n, i in enumerate(_active_items(ctx, category_id), start=1):
        rows.append([n, i.code, Paragraph(i.name, SMALL), Paragraph(i.category.name if i.category else "", SMALL),
                     i.location or "", i.unit, f"{i.quantity.normalize():f}", "", ""])
    widths = [8, 20, 48, 30, 22, 12, 20, 18, 18]
    scale = width / (sum(widths) * mm)
    t = Table(rows, colWidths=[w * mm * scale for w in widths], repeatRows=1, rowHeights=[None] + [7 * mm] * (len(rows) - 1))
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), HEAD),
                           ("FONTSIZE", (0, 0), (-1, -1), 8), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (6, 1), (-1, -1), "RIGHT")]))
    flow += [t, signature_row(["Counted by", "Checked by", "Principal"], width)]
    return Response(build(flow), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="stock-count-sheet.pdf"'})


@router.get("/export/stock.xlsx")
def export_stock(ctx: Ctx = Depends(require("inventory.export"))):
    items = _active_items(ctx, None)
    rows = [[i.code, i.name, i.category.name if i.category else None, i.location, i.unit, i.quantity,
             i.reorder_level, "LOW" if _low(i) else "", i.avg_cost, q(i.quantity * i.avg_cost)] for i in items]
    wb = export.workbook()
    export.add_sheet(wb, "Stock", ["Code", "Item", "Category", "Location", "Unit", "In stock", "Re-order at",
                                   "Alert", "Average cost", "Value"], rows, money_cols={8, 9},
                     subtitle=f"{len(rows)} items · {date.today():%d-%m-%Y}",
                     total_row=["Total", "", "", "", "", "", "", "", "", sum((r[9] for r in rows), Decimal(0))])
    return export.xlsx_response(wb, "stock.xlsx")


@router.get("/export/movements.xlsx")
def export_movements(date_from: date, date_to: date, ctx: Ctx = Depends(require("inventory.export"))):
    if date_to < date_from:
        raise HTTPException(422, "The end date is before the start date")
    rows = []
    for m in ctx.db.scalars(select(StockMovement).where(StockMovement.campus_id == ctx.campus_id,
                                                        StockMovement.on_date.between(date_from, date_to))
                            .order_by(StockMovement.on_date, StockMovement.id)):
        d = _move_out(ctx, m)
        num = lambda v: Decimal(v) if v is not None else None  # noqa: E731
        rows.append([d["movement_no"], d["on_date"], d["item"], d["reason"], num(d["quantity"]), d["unit"],
                     num(d["balance_after"]), num(d["unit_cost"]), num(d["value"]), d["supplier"] or d["issued_to"], d["reference"], d["notes"]])
    wb = export.workbook()
    export.add_sheet(wb, "Stock movements", ["No.", "Date", "Item", "Type", "Quantity", "Unit", "Balance", "Unit cost",
                                             "Value", "Supplier / issued to", "Reference", "Notes"], rows,
                     money_cols={7, 8}, subtitle=f"{date_from:%d-%m-%Y} to {date_to:%d-%m-%Y}")
    return export.xlsx_response(wb, "stock-movements.xlsx")
