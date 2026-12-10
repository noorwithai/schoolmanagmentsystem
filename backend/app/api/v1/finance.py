"""Accounts & finance: money accounts, categories, cashbook entries, transfers, bills and
financial statements. Permission module: finance.*"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import Ctx, require
from app.models import FinanceBill, FinanceCategory, FinanceEntry, MoneyAccount
from app.models.fees import PAYMENT_METHODS
from app.models.finance import CATEGORY_TYPES, MONEY_ACCOUNT_TYPES
from app.services import export
from app.services import finance as svc
from app.services.common import apply_changes, audit_ctx, paginate

router = APIRouter(prefix="/finance", tags=["finance"])
METHOD_RE = "^(" + "|".join(PAYMENT_METHODS) + ")$"
KEY = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def _d(v) -> str:
    return str(svc.q(v))


def _lookups(ctx: Ctx) -> tuple[dict, dict]:
    accounts = {a.id: a for a in ctx.db.scalars(select(MoneyAccount).where(MoneyAccount.campus_id == ctx.campus_id))}
    cats = dict(ctx.db.execute(select(FinanceCategory.id, FinanceCategory.name)
                               .where(FinanceCategory.campus_id == ctx.campus_id)).all())
    return accounts, cats


def _entry_out(row: dict) -> dict:
    return {**row, "amount_in": _d(row["amount_in"]), "amount_out": _d(row["amount_out"]),
            **({"balance": _d(row["balance"])} if "balance" in row else {})}


# ---------------------------------------------------------------- money accounts
class AccountIn(BaseModel):
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=120)
    account_type: str = Field(pattern="^(" + "|".join(MONEY_ACCOUNT_TYPES) + ")$")
    bank_name: str | None = Field(default=None, max_length=120)
    account_number: str | None = Field(default=None, max_length=50)
    opening_balance: Decimal = Field(default=Decimal("0"), ge=-100_000_000, le=100_000_000)
    receives_methods: list[str] = []
    is_active: bool = True


def _account_out(a: MoneyAccount, balance: Decimal) -> dict:
    return {"id": a.id, "code": a.code, "name": a.name, "account_type": a.account_type,
            "bank_name": a.bank_name, "account_number": a.account_number,
            "opening_balance": _d(a.opening_balance), "balance": _d(balance), "is_active": a.is_active,
            "receives_methods": [m for m in (a.receives_methods or "").split(",") if m]}


def _methods(body: AccountIn, ctx: Ctx, exclude_id: int | None = None) -> str:
    bad = [m for m in body.receives_methods if m not in PAYMENT_METHODS]
    if bad:
        raise HTTPException(422, f"Unknown payment method(s): {', '.join(bad)}")
    for other in ctx.db.scalars(select(MoneyAccount).where(MoneyAccount.campus_id == ctx.campus_id,
                                                          MoneyAccount.id != (exclude_id or 0))):
        clash = set(body.receives_methods) & set((other.receives_methods or "").split(","))
        if clash:
            raise HTTPException(409, f"{', '.join(sorted(clash))} already lands in '{other.name}'; "
                                     "each payment method can map to one account")
    return ",".join(body.receives_methods)


@router.get("/accounts")
def list_accounts(as_of: date | None = None, ctx: Ctx = Depends(require("finance.view"))):
    bal = svc.account_balances(ctx.db, ctx.campus_id, as_of=as_of)
    accounts = ctx.db.scalars(select(MoneyAccount).where(MoneyAccount.campus_id == ctx.campus_id)
                              .order_by(MoneyAccount.id)).all()
    return [_account_out(a, bal.get(a.id, a.opening_balance)) for a in accounts]


@router.post("/accounts", status_code=201)
def create_account(body: AccountIn, ctx: Ctx = Depends(require("finance.edit"))):
    data = body.model_dump()
    data["receives_methods"] = _methods(body, ctx)
    a = MoneyAccount(campus_id=ctx.campus_id, **data)
    ctx.db.add(a)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "An account with this code already exists") from None
    audit_ctx(ctx, "create", "finance_account", a.id, f"Created money account {a.name}",
              {"opening_balance": [None, str(a.opening_balance)]})
    ctx.db.commit()
    return _account_out(a, svc.account_balances(ctx.db, ctx.campus_id)[a.id])


@router.put("/accounts/{account_id}")
def update_account(account_id: int, body: AccountIn, ctx: Ctx = Depends(require("finance.edit"))):
    a = ctx.db.get(MoneyAccount, account_id)
    if a is None or a.campus_id != ctx.campus_id:
        raise HTTPException(404, "Money account not found")
    data = body.model_dump()
    data["receives_methods"] = _methods(body, ctx, a.id)
    data["opening_balance"] = svc.q(data["opening_balance"])
    if data["opening_balance"] != a.opening_balance and not ctx.has("finance.approve"):
        raise HTTPException(403, "Changing an opening balance needs finance approval permission")
    diff = apply_changes(a, data)
    audit_ctx(ctx, "update", "finance_account", a.id, f"Updated money account {a.name}", diff)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "An account with this code already exists") from None
    return _account_out(a, svc.account_balances(ctx.db, ctx.campus_id)[a.id])


# ---------------------------------------------------------------- categories
class CategoryIn(BaseModel):
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=120)
    name_ur: str | None = Field(default=None, max_length=120)
    category_type: str = Field(pattern="^(" + "|".join(CATEGORY_TYPES) + ")$")
    is_active: bool = True


def _cat_out(c: FinanceCategory) -> dict:
    return {"id": c.id, "code": c.code, "name": c.name, "name_ur": c.name_ur,
            "category_type": c.category_type, "is_system": c.is_system, "is_active": c.is_active}


@router.get("/categories")
def list_categories(ctx: Ctx = Depends(require("finance.view"))):
    return [_cat_out(c) for c in ctx.db.scalars(select(FinanceCategory).where(
        FinanceCategory.campus_id == ctx.campus_id).order_by(FinanceCategory.category_type, FinanceCategory.name))]


@router.post("/categories", status_code=201)
def create_category(body: CategoryIn, ctx: Ctx = Depends(require("finance.edit"))):
    c = FinanceCategory(campus_id=ctx.campus_id, is_system=False, **body.model_dump())
    ctx.db.add(c)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A category with this code already exists") from None
    audit_ctx(ctx, "create", "finance_category", c.id, f"Created category {c.name}")
    ctx.db.commit()
    return _cat_out(c)


@router.put("/categories/{category_id}")
def update_category(category_id: int, body: CategoryIn, ctx: Ctx = Depends(require("finance.edit"))):
    c = ctx.db.get(FinanceCategory, category_id)
    if c is None or c.campus_id != ctx.campus_id:
        raise HTTPException(404, "Category not found")
    data = body.model_dump()
    if c.is_system:  # reserved: only the display names may change
        data = {"name": data["name"], "name_ur": data["name_ur"]}
    elif data["category_type"] != c.category_type and ctx.db.scalar(
            select(FinanceEntry.id).where(FinanceEntry.category_id == c.id).limit(1)):
        raise HTTPException(409, "This category already has entries; its type cannot change")
    diff = apply_changes(c, data)
    audit_ctx(ctx, "update", "finance_category", c.id, f"Updated category {c.name}", diff)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "A category with this code already exists") from None
    return _cat_out(c)


# ---------------------------------------------------------------- entries
class EntryIn(BaseModel):
    kind: str = Field(pattern="^(income|expense)$")
    account_id: int
    category_id: int
    amount: Decimal = Field(gt=0, le=100_000_000)
    entry_date: date = Field(default_factory=date.today)
    description: str = Field(min_length=3, max_length=300)
    party: str | None = Field(default=None, max_length=150)
    method: str | None = Field(default=None, pattern=METHOD_RE)
    reference: str | None = Field(default=None, max_length=100)
    idempotency_key: str = KEY


class TransferIn(BaseModel):
    from_account_id: int
    to_account_id: int
    amount: Decimal = Field(gt=0, le=100_000_000)
    entry_date: date = Field(default_factory=date.today)
    description: str = Field(min_length=3, max_length=200)
    reference: str | None = Field(default=None, max_length=100)
    idempotency_key: str = KEY


class ReverseIn(BaseModel):
    reason: str = Field(min_length=3, max_length=200)
    on: date | None = None


@router.get("/entries")
def list_entries(start: date | None = None, end: date | None = None, account_id: int | None = None,
                 category_id: int | None = None, kind: str | None = None, source_type: str | None = None,
                 q: str | None = None, page: int = 1, page_size: int = 50,
                 ctx: Ctx = Depends(require("finance.view"))):
    stmt = select(FinanceEntry).where(FinanceEntry.campus_id == ctx.campus_id)
    if start:
        stmt = stmt.where(FinanceEntry.entry_date >= start)
    if end:
        stmt = stmt.where(FinanceEntry.entry_date <= end)
    if account_id:
        stmt = stmt.where(FinanceEntry.account_id == account_id)
    if category_id:
        stmt = stmt.where(FinanceEntry.category_id == category_id)
    if kind:
        stmt = stmt.where(FinanceEntry.kind == kind)
    if source_type:
        stmt = stmt.where(FinanceEntry.source_type == source_type)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(FinanceEntry.description.ilike(like) | FinanceEntry.party.ilike(like) |
                          FinanceEntry.voucher_no.ilike(like) | FinanceEntry.reference.ilike(like))
    rows, total = paginate(ctx.db, stmt.order_by(FinanceEntry.entry_date.desc(), FinanceEntry.id.desc()),
                           page, page_size)
    accounts, cats = _lookups(ctx)
    return {"items": [_entry_out(svc.entry_dict(e, accounts, cats)) for e in rows],
            "total": total, "page": page, "page_size": page_size}


def _get_entry(ctx: Ctx, entry_id: int) -> FinanceEntry:
    e = ctx.db.get(FinanceEntry, entry_id)
    if e is None or e.campus_id != ctx.campus_id:
        raise HTTPException(404, "Entry not found")
    return e


@router.post("/entries", status_code=201)
def create_entry(body: EntryIn, ctx: Ctx = Depends(require("finance.create"))):
    e, created = svc.create_manual(
        ctx.db, campus_id=ctx.campus_id, kind=body.kind, account_id=body.account_id,
        category_id=body.category_id, amount=body.amount, entry_date=body.entry_date,
        description=body.description, party=body.party, method=body.method, reference=body.reference,
        idempotency_key=body.idempotency_key, user_id=ctx.user.id)
    if created:
        audit_ctx(ctx, "create", "finance_entry", e.id,
                  f"{body.kind.title()} {e.voucher_no}: {e.amount_in or e.amount_out} — {e.description}")
    ctx.db.commit()
    accounts, cats = _lookups(ctx)
    return {**_entry_out(svc.entry_dict(e, accounts, cats)), "duplicate": not created}


@router.post("/transfers", status_code=201)
def create_transfer(body: TransferIn, ctx: Ctx = Depends(require("finance.create"))):
    legs, created = svc.create_transfer(
        ctx.db, campus_id=ctx.campus_id, from_account_id=body.from_account_id,
        to_account_id=body.to_account_id, amount=body.amount, entry_date=body.entry_date,
        description=body.description, reference=body.reference, idempotency_key=body.idempotency_key,
        user_id=ctx.user.id)
    if created:
        audit_ctx(ctx, "create", "finance_transfer", legs[0].id,
                  f"Transfer {legs[0].voucher_no}: {body.amount} — {body.description}")
    ctx.db.commit()
    accounts, cats = _lookups(ctx)
    return {"entries": [_entry_out(svc.entry_dict(e, accounts, cats)) for e in legs], "duplicate": not created}


@router.get("/entries/{entry_id}")
def get_entry(entry_id: int, ctx: Ctx = Depends(require("finance.view"))):
    accounts, cats = _lookups(ctx)
    return _entry_out(svc.entry_dict(_get_entry(ctx, entry_id), accounts, cats))


@router.post("/entries/{entry_id}/reverse")
def reverse_entry(entry_id: int, body: ReverseIn, ctx: Ctx = Depends(require("finance.approve"))):
    e = _get_entry(ctx, entry_id)
    revs = svc.reverse_manual(ctx.db, e, body.reason, ctx.user.id, body.on)
    audit_ctx(ctx, "reverse", "finance_entry", e.id, f"Reversed {e.voucher_no}: {body.reason}")
    ctx.db.commit()
    accounts, cats = _lookups(ctx)
    return {"reversals": [_entry_out(svc.entry_dict(r, accounts, cats)) for r in revs]}


@router.get("/entries/{entry_id}/voucher.pdf")
def entry_voucher(entry_id: int, ctx: Ctx = Depends(require("finance.print"))):
    from app.services.finance_pdf import entry_voucher_pdf
    e = _get_entry(ctx, entry_id)
    return Response(entry_voucher_pdf(ctx.db, e), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{e.voucher_no}.pdf"'})


# ---------------------------------------------------------------- bills (payable)
class BillIn(BaseModel):
    vendor: str = Field(min_length=2, max_length=150)
    vendor_reference: str | None = Field(default=None, max_length=80)
    description: str = Field(min_length=3, max_length=300)
    category_id: int
    amount: Decimal = Field(gt=0, le=100_000_000)
    bill_date: date = Field(default_factory=date.today)
    due_date: date


class BillPayIn(BaseModel):
    account_id: int
    amount: Decimal = Field(gt=0, le=100_000_000)
    paid_on: date = Field(default_factory=date.today)
    method: str | None = Field(default=None, pattern=METHOD_RE)
    reference: str | None = Field(default=None, max_length=100)
    idempotency_key: str = KEY


def _bill_out(b: FinanceBill, cats: dict) -> dict:
    return {"id": b.id, "bill_no": b.bill_no, "vendor": b.vendor, "vendor_reference": b.vendor_reference,
            "description": b.description, "category_id": b.category_id, "category": cats.get(b.category_id),
            "bill_date": b.bill_date, "due_date": b.due_date, "amount": _d(b.amount),
            "paid_amount": _d(b.paid_amount), "balance": _d(b.balance), "status": b.status,
            "overdue": b.status in ("unpaid", "partial") and b.due_date < date.today(),
            "cancelled_reason": b.cancelled_reason}


def _get_bill(ctx: Ctx, bill_id: int) -> FinanceBill:
    b = ctx.db.get(FinanceBill, bill_id)
    if b is None or b.campus_id != ctx.campus_id:
        raise HTTPException(404, "Bill not found")
    return b


@router.get("/bills")
def list_bills(status: str | None = None, q: str | None = None, page: int = 1, page_size: int = 50,
               ctx: Ctx = Depends(require("finance.view"))):
    stmt = select(FinanceBill).where(FinanceBill.campus_id == ctx.campus_id)
    if status == "open":
        stmt = stmt.where(FinanceBill.status.in_(("unpaid", "partial")))
    elif status:
        stmt = stmt.where(FinanceBill.status == status)
    if q:
        stmt = stmt.where(FinanceBill.vendor.ilike(f"%{q}%") | FinanceBill.bill_no.ilike(f"%{q}%"))
    rows, total = paginate(ctx.db, stmt.order_by(FinanceBill.due_date.desc(), FinanceBill.id.desc()),
                           page, page_size)
    _, cats = _lookups(ctx)
    return {"items": [_bill_out(b, cats) for b in rows], "total": total, "page": page, "page_size": page_size}


@router.post("/bills", status_code=201)
def create_bill(body: BillIn, ctx: Ctx = Depends(require("finance.create"))):
    b = svc.create_bill(ctx.db, campus_id=ctx.campus_id, user_id=ctx.user.id, **body.model_dump())
    audit_ctx(ctx, "create", "finance_bill", b.id, f"Bill {b.bill_no} from {b.vendor}: {b.amount}")
    ctx.db.commit()
    return _bill_out(b, _lookups(ctx)[1])


@router.post("/bills/{bill_id}/pay", status_code=201)
def pay_bill(bill_id: int, body: BillPayIn, ctx: Ctx = Depends(require("finance.create"))):
    b = _get_bill(ctx, bill_id)
    e, created = svc.pay_bill(ctx.db, b, user_id=ctx.user.id, **body.model_dump())
    if created:
        audit_ctx(ctx, "pay", "finance_bill", b.id, f"Paid {body.amount} on {b.bill_no} ({e.voucher_no})")
    ctx.db.commit()
    return {"bill": _bill_out(b, _lookups(ctx)[1]), "entry_id": e.id, "voucher_no": e.voucher_no,
            "duplicate": not created}


@router.post("/bills/{bill_id}/cancel")
def cancel_bill(bill_id: int, body: ReverseIn, ctx: Ctx = Depends(require("finance.approve"))):
    b = _get_bill(ctx, bill_id)
    svc.cancel_bill(ctx.db, b, body.reason)
    audit_ctx(ctx, "cancel", "finance_bill", b.id, f"Cancelled {b.bill_no}: {body.reason}")
    ctx.db.commit()
    return _bill_out(b, _lookups(ctx)[1])


# ---------------------------------------------------------------- reports
def _range(start: date, end: date) -> None:
    if end < start:
        raise HTTPException(422, "End date must be on or after the start date")


@router.get("/reports/summary")
def summary(ctx: Ctx = Depends(require("finance.view"))):
    today = date.today()
    start = today.replace(day=1)
    accounts = list_accounts(None, ctx)
    month = svc.income_expenditure(ctx.db, ctx.campus_id, start, today)
    fy = svc.fy_start_for(ctx.db, ctx.campus_id, today)
    year = svc.income_expenditure(ctx.db, ctx.campus_id, fy, today)
    rp = svc.receivables_payables(ctx.db, ctx.campus_id, today)
    return {"accounts": accounts,
            "total_balance": _d(sum((Decimal(a["balance"]) for a in accounts if a["is_active"]), Decimal("0"))),
            "month": {"income": _d(month["total_income"]), "expenses": _d(month["total_expenses"]),
                      "surplus": _d(month["surplus"])},
            "year": {"start": fy, "income": _d(year["total_income"]), "expenses": _d(year["total_expenses"]),
                     "surplus": _d(year["surplus"])},
            "receivable": {k: (_d(v) if not isinstance(v, dict) else {a: _d(b) for a, b in v.items()})
                           for k, v in rp["receivable"].items()},
            "payable": {"bills": _d(rp["payable"]["bills"]), "salaries": _d(rp["payable"]["salaries"])}}


@router.get("/reports/cashbook")
def cashbook(start: date, end: date, account_id: int | None = None,
             format: str = Query(default="json", pattern="^(json|xlsx)$"),
             ctx: Ctx = Depends(require("finance.view"))):
    _range(start, end)
    data = svc.cashbook(ctx.db, ctx.campus_id, start, end, account_id)
    if format == "xlsx":
        if not ctx.has("finance.export"):
            raise HTTPException(403, "Missing permission: finance.export")
        wb = export.workbook()
        rows = [[r["date"], r["voucher_no"], r["account"], r["category"] or "", r["party"] or "",
                 r["description"], r["amount_in"], r["amount_out"], r["balance"]] for r in data["entries"]]
        rows.insert(0, ["", "", "", "", "", "Opening balance", None, None, data["opening_balance"]])
        export.add_sheet(wb, "Cashbook", ["Date", "Voucher", "Account", "Category", "Party", "Description",
                                          "In", "Out", "Balance"], rows,
                         subtitle=f"{start:%d-%m-%Y} to {end:%d-%m-%Y}", money_cols={6, 7, 8},
                         total_row=["", "", "", "", "", "Totals / closing", data["total_in"], data["total_out"],
                                    data["closing_balance"]])
        audit_ctx(ctx, "export", "finance_report", None, f"Cashbook {start}..{end}")
        ctx.db.commit()
        return export.xlsx_response(wb, f"cashbook_{start}_{end}.xlsx")
    return {**data, "opening_balance": _d(data["opening_balance"]), "total_in": _d(data["total_in"]),
            "total_out": _d(data["total_out"]), "closing_balance": _d(data["closing_balance"]),
            "entries": [_entry_out(r) for r in data["entries"]]}


def _ie_json(d: dict) -> dict:
    return {**d, "income": [{**r, "amount": _d(r["amount"])} for r in d["income"]],
            "expenses": [{**r, "amount": _d(r["amount"])} for r in d["expenses"]],
            "total_income": _d(d["total_income"]), "total_expenses": _d(d["total_expenses"]),
            "surplus": _d(d["surplus"])}


@router.get("/reports/income-expenditure")
def income_expenditure(start: date, end: date, format: str = Query(default="json", pattern="^(json|xlsx|pdf)$"),
                       ctx: Ctx = Depends(require("finance.view"))):
    _range(start, end)
    d = svc.income_expenditure(ctx.db, ctx.campus_id, start, end)
    if format == "pdf":
        if not ctx.has("finance.print"):
            raise HTTPException(403, "Missing permission: finance.print")
        from app.services.finance_pdf import statement_pdf
        return Response(statement_pdf(ctx.db, ctx.campus_id, d, "INCOME & EXPENDITURE STATEMENT"),
                        media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="income_expenditure_{start}_{end}.pdf"'})
    if format == "xlsx":
        if not ctx.has("finance.export"):
            raise HTTPException(403, "Missing permission: finance.export")
        wb = export.workbook()
        rows = ([["Income", r["name"], r["amount"]] for r in d["income"]] +
                [["", "Total income", d["total_income"]]] +
                [["Expenditure", r["name"], r["amount"]] for r in d["expenses"]] +
                [["", "Total expenditure", d["total_expenses"]]])
        export.add_sheet(wb, "Income & Expenditure", ["Section", "Category", "Amount"], rows,
                         subtitle=f"{start:%d-%m-%Y} to {end:%d-%m-%Y} (cash basis)", money_cols={2},
                         total_row=["", "Surplus / (deficit)", d["surplus"]])
        audit_ctx(ctx, "export", "finance_report", None, f"Income & expenditure {start}..{end}")
        ctx.db.commit()
        return export.xlsx_response(wb, f"income_expenditure_{start}_{end}.xlsx")
    return _ie_json(d)


@router.get("/reports/annual")
def annual(fy_start: date | None = None, format: str = Query(default="json", pattern="^(json|xlsx)$"),
           ctx: Ctx = Depends(require("finance.view"))):
    fy = (fy_start.replace(day=1) if fy_start else svc.fy_start_for(ctx.db, ctx.campus_id, date.today()))
    d = svc.annual_report(ctx.db, ctx.campus_id, fy)
    if format == "xlsx":
        if not ctx.has("finance.export"):
            raise HTTPException(403, "Missing permission: finance.export")
        wb = export.workbook()
        periods = [m["period"] for m in d["months"]]
        export.add_sheet(wb, "Monthly totals", ["Month", "Income", "Expenditure", "Surplus"],
                         [[m["period"], m["income"], m["expenses"], m["surplus"]] for m in d["months"]],
                         subtitle=f"Financial year from {fy:%B %Y}", money_cols={1, 2, 3},
                         total_row=["Total", d["total_income"], d["total_expenses"], d["surplus"]])
        export.add_sheet(wb, "By category", ["Type", "Category", *periods, "Total"],
                         [[c["type"].title(), c["name"], *c["months"], c["total"]] for c in d["categories"]],
                         money_cols=set(range(2, 15)))
        audit_ctx(ctx, "export", "finance_report", None, f"Annual report from {fy}")
        ctx.db.commit()
        return export.xlsx_response(wb, f"annual_report_{fy:%Y-%m}.xlsx")
    return {"fy_start": d["fy_start"],
            "months": [{**m, "income": _d(m["income"]), "expenses": _d(m["expenses"]),
                        "surplus": _d(m["surplus"])} for m in d["months"]],
            "categories": [{**c, "months": [_d(v) for v in c["months"]], "total": _d(c["total"])}
                           for c in d["categories"]],
            "total_income": _d(d["total_income"]), "total_expenses": _d(d["total_expenses"]),
            "surplus": _d(d["surplus"])}


@router.get("/reports/monthly-statement")
def monthly_statement(period: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                      ctx: Ctx = Depends(require("finance.view"))):
    start, end = svc.month_bounds(period)
    opening = svc.account_balances(ctx.db, ctx.campus_id, before=start)
    closing = svc.account_balances(ctx.db, ctx.campus_id, as_of=end)
    accounts = ctx.db.scalars(select(MoneyAccount).where(MoneyAccount.campus_id == ctx.campus_id)
                              .order_by(MoneyAccount.id)).all()
    return {"period": period, "income_expenditure": _ie_json(svc.income_expenditure(ctx.db, ctx.campus_id, start, end)),
            "accounts": [{"id": a.id, "name": a.name, "opening": _d(opening[a.id]), "closing": _d(closing[a.id]),
                          "movement": _d(closing[a.id] - opening[a.id])} for a in accounts],
            "position": receivables_payables(end, ctx)}


@router.get("/reports/receivables-payables")
def receivables_payables(as_of: date | None = None, ctx: Ctx = Depends(require("finance.view"))):
    d = svc.receivables_payables(ctx.db, ctx.campus_id, as_of or date.today())
    r, p = d["receivable"], d["payable"]
    return {"as_of": d["as_of"],
            "receivable": {"fees": _d(r["fees"]), "staff_advances": _d(r["staff_advances"]),
                           "fee_aging": {k: _d(v) for k, v in r["fee_aging"].items()}},
            "payable": {"bills": _d(p["bills"]), "salaries": _d(p["salaries"]),
                        "bill_list": [{**b, "balance": _d(b["balance"])} for b in p["bill_list"]]}}
