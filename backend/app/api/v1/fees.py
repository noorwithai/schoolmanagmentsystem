"""Fee heads, structures, vouchers, payments, reversals, fines and fee reports."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import Ctx, require
from app.models import (
    AcademicSession,
    FeeHead,
    FeeInvoice,
    FeePayment,
    FeeRefund,
    FeeStructure,
    SchoolClass,
    Section,
    Student,
    StudentFeeOverride,
    StudentLedgerEntry,
    User,
)
from app.models.fees import FEE_FREQUENCIES, PAYMENT_METHODS
from app.services import fees as svc
from app.services.common import apply_changes, audit_ctx, paginate

router = APIRouter(prefix="/fees", tags=["fees"])
PERIOD_RE = r"^\d{4}-(0[1-9]|1[0-2])$"


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- heads
class FeeHeadIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    name_ur: str | None = Field(default=None, max_length=80)
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    frequency: str = Field(default="monthly", pattern="^(" + "|".join(FEE_FREQUENCIES) + ")$")
    discount_applicable: bool = True
    is_active: bool = True


class FeeHeadOut(FeeHeadIn, ORM):
    id: int


@router.get("/heads", response_model=list[FeeHeadOut])
def list_heads(ctx: Ctx = Depends(require("fees.view"))):
    return ctx.db.scalars(select(FeeHead).where(FeeHead.campus_id == ctx.campus_id)
                          .order_by(FeeHead.id)).all()


@router.post("/heads", response_model=FeeHeadOut, status_code=201)
def create_head(body: FeeHeadIn, ctx: Ctx = Depends(require("fees.create"))):
    h = FeeHead(campus_id=ctx.campus_id, **body.model_dump())
    ctx.db.add(h)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Fee head code already exists") from None
    audit_ctx(ctx, "create", "fee_head", h.id, f"Created fee head {h.name}")
    ctx.db.commit()
    return h


@router.put("/heads/{head_id}", response_model=FeeHeadOut)
def update_head(head_id: int, body: FeeHeadIn, ctx: Ctx = Depends(require("fees.edit"))):
    h = ctx.db.get(FeeHead, head_id)
    if h is None or h.campus_id != ctx.campus_id:
        raise HTTPException(404, "Fee head not found")
    diff = apply_changes(h, body.model_dump())
    audit_ctx(ctx, "update", "fee_head", h.id, f"Updated fee head {h.name}", diff)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Fee head code already exists") from None
    return h


# ---------------------------------------------------------------- structures
class StructureLine(BaseModel):
    fee_head_id: int
    amount: Decimal = Field(ge=0, le=10_000_000, decimal_places=2)


class StructureIn(BaseModel):
    class_id: int
    lines: list[StructureLine]


@router.get("/structures")
def get_structures(session_id: int | None = None, ctx: Ctx = Depends(require("fees.view"))):
    sid = session_id or ctx.current_session().id
    rows = ctx.db.scalars(select(FeeStructure).where(FeeStructure.campus_id == ctx.campus_id,
                                                     FeeStructure.session_id == sid))
    out: dict[int, dict] = {}
    for fs in rows:
        out.setdefault(fs.class_id, {})[fs.fee_head_id] = str(fs.amount)
    return {"session_id": sid, "classes": out}


@router.put("/structures")
def set_structure(body: StructureIn, session_id: int | None = None,
                  ctx: Ctx = Depends(require("fees.edit"))):
    sid = session_id or ctx.current_session().id
    sess = ctx.db.get(AcademicSession, sid)
    cls = ctx.db.get(SchoolClass, body.class_id)
    if sess is None or sess.campus_id != ctx.campus_id or cls is None or cls.campus_id != ctx.campus_id:
        raise HTTPException(404, "Session or class not found")
    heads = {h.id for h in ctx.db.scalars(select(FeeHead).where(FeeHead.campus_id == ctx.campus_id))}
    existing = {fs.fee_head_id: fs for fs in ctx.db.scalars(select(FeeStructure).where(
        FeeStructure.session_id == sid, FeeStructure.class_id == cls.id))}
    changes = {}
    for line in body.lines:
        if line.fee_head_id not in heads:
            raise HTTPException(422, f"Unknown fee head {line.fee_head_id}")
        amt = svc.q(line.amount)
        fs = existing.get(line.fee_head_id)
        if fs is None:
            ctx.db.add(FeeStructure(campus_id=ctx.campus_id, session_id=sid, class_id=cls.id,
                                    fee_head_id=line.fee_head_id, amount=amt))
            changes[line.fee_head_id] = [None, str(amt)]
        elif fs.amount != amt:
            changes[line.fee_head_id] = [str(fs.amount), str(amt)]
            fs.amount = amt
    audit_ctx(ctx, "update", "fee_structure", cls.id, f"Fee structure for {cls.name}",
              {str(k): v for k, v in changes.items()})
    ctx.db.commit()
    return get_structures(sid, ctx)


class OverrideIn(BaseModel):
    fee_head_id: int
    amount: Decimal = Field(ge=0, le=10_000_000)
    reason: str | None = Field(default=None, max_length=200)


@router.put("/students/{student_id}/overrides")
def set_override(student_id: int, body: OverrideIn, ctx: Ctx = Depends(require("fees.approve"))):
    st = ctx.get_student(student_id)
    sid = ctx.current_session().id
    head = ctx.db.get(FeeHead, body.fee_head_id)
    if head is None or head.campus_id != ctx.campus_id:
        raise HTTPException(404, "Fee head not found")
    o = ctx.db.scalar(select(StudentFeeOverride).where(
        StudentFeeOverride.student_id == st.id, StudentFeeOverride.session_id == sid,
        StudentFeeOverride.fee_head_id == head.id))
    old = str(o.amount) if o else None
    if o is None:
        o = StudentFeeOverride(student_id=st.id, session_id=sid, fee_head_id=head.id,
                               amount=svc.q(body.amount), reason=body.reason)
        ctx.db.add(o)
    else:
        o.amount, o.reason = svc.q(body.amount), body.reason
    audit_ctx(ctx, "update", "fee_override", st.id, f"{head.name} for {st.full_name}",
              {"amount": [old, str(body.amount)], "reason": body.reason})
    ctx.db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- vouchers
class GenerateIn(BaseModel):
    period: str = Field(pattern=PERIOD_RE)
    kind: str = Field(default="monthly", pattern=r"^(monthly|admission|custom|exam|annual)$")
    section_ids: list[int] | None = None
    class_ids: list[int] | None = None
    student_ids: list[int] | None = None
    fee_head_ids: list[int] | None = None
    issue_date: date | None = None
    due_date: date | None = None


@router.post("/invoices/generate")
def generate(body: GenerateIn, ctx: Ctx = Depends(require("fees.create"))):
    session = ctx.current_session()
    if body.kind != "monthly" and not body.fee_head_ids:
        raise HTTPException(422, "Select the fee heads to bill for non-monthly vouchers")
    section_ids = body.section_ids
    if body.class_ids:
        section_ids = list(set(section_ids or []) | set(ctx.db.scalars(
            select(Section.id).where(Section.campus_id == ctx.campus_id,
                                     Section.class_id.in_(body.class_ids)))))
    result = svc.generate_invoices(
        ctx.db, campus_id=ctx.campus_id, session=session, period=body.period, kind=body.kind,
        section_ids=section_ids, student_ids=body.student_ids, fee_head_ids=body.fee_head_ids,
        issue_date=body.issue_date, due_date=body.due_date, user_id=ctx.user.id)
    audit_ctx(ctx, "generate", "fee_invoice", None,
              f"Generated {result['created']} vouchers for {body.period} ({body.kind})",
              {k: v for k, v in result.items() if k != "invoice_ids"})
    ctx.db.commit()
    return result


def _inv_dict(inv: FeeInvoice, st: Student | None = None, section: str | None = None) -> dict:
    return {"id": inv.id, "invoice_no": inv.invoice_no, "student_id": inv.student_id,
            "student_name": st.full_name if st else None,
            "admission_no": st.admission_no if st else None,
            "father_name": st.father_name if st else None, "section": section,
            "period": inv.period, "kind": inv.kind, "issue_date": inv.issue_date,
            "due_date": inv.due_date, "gross_amount": str(inv.gross_amount),
            "discount_amount": str(inv.discount_amount), "fine_amount": str(inv.fine_amount),
            "net_amount": str(inv.net_amount), "paid_amount": str(inv.paid_amount),
            "balance": str(inv.balance), "status": inv.status,
            "items": [{"description": i.description, "amount": str(i.amount),
                       "discount": str(i.discount)} for i in inv.items]}


@router.get("/invoices")
def list_invoices(period: str | None = Query(default=None, pattern=PERIOD_RE),
                  status: str | None = None, section_id: int | None = None,
                  student_id: int | None = None, q: str | None = None,
                  page: int = 1, page_size: int = 50, ctx: Ctx = Depends(require("fees.view"))):
    stmt = (select(FeeInvoice).join(Student, Student.id == FeeInvoice.student_id)
            .where(FeeInvoice.campus_id == ctx.campus_id))
    if period:
        stmt = stmt.where(FeeInvoice.period == period)
    if status == "open":
        stmt = stmt.where(FeeInvoice.status.in_(("unpaid", "partial")))
    elif status:
        stmt = stmt.where(FeeInvoice.status == status)
    if section_id:
        stmt = stmt.where(FeeInvoice.section_id == section_id)
    if student_id:
        stmt = stmt.where(FeeInvoice.student_id == student_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Student.first_name.ilike(like) | Student.admission_no.ilike(like) |
                          FeeInvoice.invoice_no.ilike(like) | Student.father_name.ilike(like))
    rows, total = paginate(ctx.db, stmt.order_by(FeeInvoice.id.desc()), page, page_size)
    students = {s.id: s for s in ctx.db.scalars(select(Student).where(
        Student.id.in_({r.student_id for r in rows})))} if rows else {}
    labels = {s.id: s.label for s in ctx.db.scalars(select(Section).where(
        Section.id.in_({r.section_id for r in rows if r.section_id})))} if rows else {}
    return {"items": [_inv_dict(r, students.get(r.student_id), labels.get(r.section_id)) for r in rows],
            "total": total, "page": page, "page_size": page_size}


def _get_invoice(ctx: Ctx, invoice_id: int) -> FeeInvoice:
    inv = ctx.db.get(FeeInvoice, invoice_id)
    if inv is None or inv.campus_id != ctx.campus_id:
        raise HTTPException(404, "Voucher not found")
    return inv


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: int, ctx: Ctx = Depends(require("fees.view"))):
    inv = _get_invoice(ctx, invoice_id)
    st = ctx.db.get(Student, inv.student_id)
    sec = ctx.db.get(Section, inv.section_id) if inv.section_id else None
    return _inv_dict(inv, st, sec.label if sec else None)


@router.get("/invoices/{invoice_id}/voucher.pdf")
def voucher_pdf(invoice_id: int, ctx: Ctx = Depends(require("fees.print"))):
    from app.services.fee_pdf import voucher_pdf as render
    inv = _get_invoice(ctx, invoice_id)
    pdf = render(ctx, inv)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{inv.invoice_no}.pdf"'})


@router.get("/vouchers.pdf")
def bulk_vouchers_pdf(period: str = Query(pattern=PERIOD_RE), section_id: int | None = None,
                      ctx: Ctx = Depends(require("fees.print"))):
    from app.services.fee_pdf import bulk_vouchers_pdf as render
    stmt = select(FeeInvoice).where(FeeInvoice.campus_id == ctx.campus_id,
                                    FeeInvoice.period == period, FeeInvoice.status != "cancelled")
    if section_id:
        stmt = stmt.where(FeeInvoice.section_id == section_id)
    invs = list(ctx.db.scalars(stmt.order_by(FeeInvoice.section_id, FeeInvoice.id)))
    if not invs:
        raise HTTPException(404, "No vouchers found for this selection")
    return Response(render(ctx, invs), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="vouchers_{period}.pdf"'})


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/invoices/{invoice_id}/cancel")
def cancel(invoice_id: int, body: ReasonIn, ctx: Ctx = Depends(require("fees.approve"))):
    inv = _get_invoice(ctx, invoice_id)
    svc.cancel_invoice(ctx.db, inv, body.reason, ctx.user.id)
    audit_ctx(ctx, "cancel", "fee_invoice", inv.id, f"Cancelled {inv.invoice_no}: {body.reason}")
    ctx.db.commit()
    return get_invoice(invoice_id, ctx)


class WaiveIn(ReasonIn):
    amount: Decimal = Field(gt=0)


@router.post("/invoices/{invoice_id}/waive-fine")
def waive(invoice_id: int, body: WaiveIn, ctx: Ctx = Depends(require("fees.approve"))):
    inv = _get_invoice(ctx, invoice_id)
    svc.waive_fine(ctx.db, inv, body.amount, body.reason, ctx.user.id)
    audit_ctx(ctx, "waive_fine", "fee_invoice", inv.id, f"Waived {body.amount} on {inv.invoice_no}")
    ctx.db.commit()
    return get_invoice(invoice_id, ctx)


class FinesIn(BaseModel):
    as_of: date = Field(default_factory=date.today)


@router.post("/apply-fines")
def apply_fines(body: FinesIn, ctx: Ctx = Depends(require("fees.edit"))):
    res = svc.apply_late_fines(ctx.db, ctx.campus_id, body.as_of, ctx.user.id)
    audit_ctx(ctx, "apply_fines", "fee_invoice", None, f"Applied late fines as of {body.as_of}", res)
    ctx.db.commit()
    return res


# ---------------------------------------------------------------- payments
class PaymentIn(BaseModel):
    student_id: int
    amount: Decimal = Field(gt=0, le=10_000_000)
    method: str = Field(pattern="^(" + "|".join(PAYMENT_METHODS) + ")$")
    reference: str | None = Field(default=None, max_length=100)
    paid_on: date = Field(default_factory=date.today)
    invoice_ids: list[int] | None = None
    remarks: str | None = Field(default=None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def _pay_dict(p: FeePayment, st: Student | None = None, cashier: str | None = None) -> dict:
    return {"id": p.id, "receipt_no": p.receipt_no, "student_id": p.student_id,
            "student_name": st.full_name if st else None,
            "admission_no": st.admission_no if st else None,
            "amount": str(p.amount), "method": p.method, "reference": p.reference,
            "paid_on": p.paid_on, "status": p.status, "remarks": p.remarks,
            "received_by": cashier, "reversal_reason": p.reversal_reason,
            "allocations": [{"invoice_id": a.invoice_id, "amount": str(a.amount)} for a in p.allocations]}


@router.post("/payments", status_code=201)
def collect(body: PaymentIn, ctx: Ctx = Depends(require("fee_payments.create"))):
    st = ctx.get_student(body.student_id, include_deleted=False)
    pay, created = svc.record_payment(
        ctx.db, campus_id=ctx.campus_id, student=st, amount=body.amount, method=body.method,
        paid_on=body.paid_on, idempotency_key=body.idempotency_key, reference=body.reference,
        invoice_ids=body.invoice_ids, remarks=body.remarks, user_id=ctx.user.id)
    if created:
        audit_ctx(ctx, "create", "fee_payment", pay.id,
                  f"Received {pay.amount} from {st.full_name} ({pay.receipt_no}, {pay.method})")
    try:
        ctx.db.commit()
    except IntegrityError:  # concurrent duplicate submit with the same key
        ctx.db.rollback()
        pay = svc.existing_for_key(ctx.db, body.idempotency_key, st.id, body.amount)
        if pay is None:
            raise
        created = False
    out = _pay_dict(pay, st, ctx.user.full_name)
    out["duplicate"] = not created
    out["student_balance"] = str(svc.ledger_balance(ctx.db, st.id))
    return out


@router.get("/payments")
def list_payments(start: date | None = None, end: date | None = None,
                  method: str | None = None, student_id: int | None = None,
                  include_reversed: bool = True, page: int = 1, page_size: int = 50,
                  ctx: Ctx = Depends(require("fee_payments.view"))):
    stmt = select(FeePayment).where(FeePayment.campus_id == ctx.campus_id)
    if start:
        stmt = stmt.where(FeePayment.paid_on >= start)
    if end:
        stmt = stmt.where(FeePayment.paid_on <= end)
    if method:
        stmt = stmt.where(FeePayment.method == method)
    if student_id:
        stmt = stmt.where(FeePayment.student_id == student_id)
    if not include_reversed:
        stmt = stmt.where(FeePayment.status == "posted")
    rows, total = paginate(ctx.db, stmt.order_by(FeePayment.id.desc()), page, page_size)
    sts = {s.id: s for s in ctx.db.scalars(select(Student).where(
        Student.id.in_({r.student_id for r in rows})))} if rows else {}
    users = dict(ctx.db.execute(select(User.id, User.full_name).where(
        User.id.in_({r.received_by_id for r in rows if r.received_by_id}))).all()) if rows else {}
    return {"items": [_pay_dict(r, sts.get(r.student_id), users.get(r.received_by_id)) for r in rows],
            "total": total, "page": page, "page_size": page_size}


def _get_payment(ctx: Ctx, payment_id: int) -> FeePayment:
    p = ctx.db.get(FeePayment, payment_id)
    if p is None or p.campus_id != ctx.campus_id:
        raise HTTPException(404, "Payment not found")
    return p


@router.get("/payments/{payment_id}/receipt.pdf")
def receipt_pdf(payment_id: int, ctx: Ctx = Depends(require("fee_payments.view"))):
    from app.services.fee_pdf import receipt_pdf as render
    p = _get_payment(ctx, payment_id)
    return Response(render(ctx, p), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{p.receipt_no}.pdf"'})


@router.post("/payments/{payment_id}/reverse")
def reverse(payment_id: int, body: ReasonIn, ctx: Ctx = Depends(require("fee_payments.approve"))):
    p = _get_payment(ctx, payment_id)
    svc.reverse_payment(ctx.db, p, body.reason, ctx.user.id)
    audit_ctx(ctx, "reverse", "fee_payment", p.id, f"Reversed {p.receipt_no}: {body.reason}")
    ctx.db.commit()
    return _pay_dict(p)


# ---------------------------------------------------------------- student account
@router.get("/students/{student_id}/account")
def student_account(student_id: int, ctx: Ctx = Depends(require("fees.view"))):
    st = ctx.get_student(student_id, include_deleted=True)
    entries = ctx.db.scalars(select(StudentLedgerEntry).where(
        StudentLedgerEntry.student_id == st.id).order_by(StudentLedgerEntry.entry_date,
                                                         StudentLedgerEntry.id)).all()
    running = Decimal("0")
    rows = []
    for e in entries:
        running += e.debit - e.credit
        rows.append({"date": e.entry_date, "type": e.entry_type, "description": e.description,
                     "debit": str(e.debit), "credit": str(e.credit), "balance": str(svc.q(running))})
    open_inv = svc.open_invoices(ctx.db, st.id)
    return {"student_id": st.id, "full_name": st.full_name, "admission_no": st.admission_no,
            "balance": str(svc.ledger_balance(ctx.db, st.id)),
            "advance_credit": str(svc.student_credit(ctx.db, st.id)),
            "discount_percent": str(svc.discount_percent_for(ctx.db, st)),
            "open_invoices": [_inv_dict(i, st) for i in open_inv], "ledger": rows}


# ---------------------------------------------------------------- reports
# ---------------------------------------------------------------- refunds
class RefundIn(BaseModel):
    student_id: int
    amount: Decimal = Field(gt=0, le=10_000_000)
    method: str = Field(pattern="^(" + "|".join(PAYMENT_METHODS) + ")$")
    reference: str | None = Field(default=None, max_length=100)
    refunded_on: date = Field(default_factory=date.today)
    reason: str = Field(min_length=3, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def _refund_dict(r: FeeRefund, st: Student | None = None) -> dict:
    return {"id": r.id, "refund_no": r.refund_no, "student_id": r.student_id,
            "student_name": st.full_name if st else None, "amount": str(r.amount), "method": r.method,
            "reference": r.reference, "refunded_on": r.refunded_on, "reason": r.reason}


@router.post("/refunds", status_code=201)
def refund(body: RefundIn, ctx: Ctx = Depends(require("fee_payments.approve"))):
    st = ctx.get_student(body.student_id, include_deleted=True)
    r, created = svc.refund_credit(ctx.db, campus_id=ctx.campus_id, student=st, amount=body.amount,
                                   method=body.method, refunded_on=body.refunded_on, reason=body.reason,
                                   reference=body.reference, idempotency_key=body.idempotency_key,
                                   user_id=ctx.user.id)
    if created:
        audit_ctx(ctx, "create", "fee_refund", r.id, f"Refunded {r.amount} to {st.full_name} ({r.refund_no})")
    ctx.db.commit()
    return {**_refund_dict(r, st), "duplicate": not created,
            "student_balance": str(svc.ledger_balance(ctx.db, st.id))}


@router.get("/refunds")
def list_refunds(student_id: int | None = None, ctx: Ctx = Depends(require("fee_payments.view"))):
    stmt = select(FeeRefund).where(FeeRefund.campus_id == ctx.campus_id)
    if student_id:
        stmt = stmt.where(FeeRefund.student_id == student_id)
    rows = ctx.db.scalars(stmt.order_by(FeeRefund.id.desc()).limit(500)).all()
    sts = {s.id: s for s in ctx.db.scalars(select(Student).where(
        Student.id.in_({r.student_id for r in rows})))} if rows else {}
    return [_refund_dict(r, sts.get(r.student_id)) for r in rows]


# ---------------------------------------------------------------- installments
class InstallmentIn(BaseModel):
    due_date: date
    amount: Decimal = Field(gt=0, le=10_000_000)


class InstallmentsIn(BaseModel):
    installments: list[InstallmentIn] = Field(max_length=12)


def _plan(ctx: Ctx, inv: FeeInvoice) -> dict:
    plan = svc.installments(ctx.db, inv.id)
    covered, out = Decimal("0"), []
    for i in plan:
        covered += i.amount
        out.append({"seq": i.seq, "due_date": i.due_date, "amount": str(i.amount),
                    "status": "paid" if inv.paid_amount >= covered else
                    "partial" if inv.paid_amount > covered - i.amount else "unpaid"})
    return {"invoice_id": inv.id, "invoice_no": inv.invoice_no, "total": str(inv.net_amount + inv.fine_amount),
            "paid_amount": str(inv.paid_amount), "due_date": inv.due_date, "installments": out}


@router.get("/invoices/{invoice_id}/installments")
def get_installments(invoice_id: int, ctx: Ctx = Depends(require("fees.view"))):
    return _plan(ctx, _get_invoice(ctx, invoice_id))


@router.put("/invoices/{invoice_id}/installments")
def put_installments(invoice_id: int, body: InstallmentsIn, ctx: Ctx = Depends(require("fees.edit"))):
    inv = _get_invoice(ctx, invoice_id)
    svc.set_installments(ctx.db, inv, [(i.due_date, i.amount) for i in body.installments])
    audit_ctx(ctx, "update", "fee_installments", inv.id,
              f"{len(body.installments)} installment(s) on {inv.invoice_no}",
              {"plan": [None, [f"{i.due_date}:{i.amount}" for i in body.installments]]})
    ctx.db.commit()
    return _plan(ctx, inv)


# ---------------------------------------------------------------- reports
def _export_allowed(ctx: Ctx) -> None:
    if not ctx.has("fees.export"):
        raise HTTPException(403, "Missing permission: fees.export")


@router.get("/reports/collection")
def collection_report(start: date, end: date, format: str = Query(default="json", pattern="^(json|xlsx)$"),
                      ctx: Ctx = Depends(require("fees.view"))):
    if end < start:
        raise HTTPException(422, "End date must be after start date")
    if format == "xlsx":
        _export_allowed(ctx)
        return _collection_xlsx(ctx, start, end)
    where = (FeePayment.campus_id == ctx.campus_id, FeePayment.status == "posted",
             FeePayment.paid_on.between(start, end))
    by_method = dict(ctx.db.execute(select(FeePayment.method, func.sum(FeePayment.amount))
                                    .where(*where).group_by(FeePayment.method)).all())
    by_day = ctx.db.execute(select(FeePayment.paid_on, func.sum(FeePayment.amount), func.count())
                            .where(*where).group_by(FeePayment.paid_on)
                            .order_by(FeePayment.paid_on)).all()
    total = sum((Decimal(str(v)) for v in by_method.values()), Decimal("0"))
    return {"start": start, "end": end, "total": str(svc.q(total)),
            "by_method": {k: str(svc.q(Decimal(str(v)))) for k, v in by_method.items()},
            "by_day": [{"date": d, "amount": str(svc.q(Decimal(str(a)))), "count": n}
                       for d, a, n in by_day]}


def _collection_xlsx(ctx: Ctx, start: date, end: date):
    from app.services import export
    pays = ctx.db.scalars(select(FeePayment).where(
        FeePayment.campus_id == ctx.campus_id, FeePayment.paid_on.between(start, end))
        .order_by(FeePayment.paid_on, FeePayment.id)).all()
    sts = {s.id: s for s in ctx.db.scalars(select(Student).where(
        Student.id.in_({p.student_id for p in pays})))} if pays else {}
    rows = [[p.paid_on, p.receipt_no, sts[p.student_id].admission_no, sts[p.student_id].full_name,
             p.method, p.reference or "", p.status, p.amount if p.status == "posted" else Decimal("0")]
            for p in pays]
    total = sum((r[-1] for r in rows), Decimal("0"))
    wb = export.workbook()
    export.add_sheet(wb, "Fee collection", ["Date", "Receipt", "Admission No", "Student", "Method",
                                            "Reference", "Status", "Amount"], rows,
                     subtitle=f"{start:%d-%m-%Y} to {end:%d-%m-%Y} (reversed receipts count as 0)",
                     money_cols={7}, total_row=["Total", "", "", "", "", "", "", total])
    audit_ctx(ctx, "export", "fee_report", None, f"Collection report {start}..{end}")
    ctx.db.commit()
    return export.xlsx_response(wb, f"fee_collection_{start}_{end}.xlsx")


@router.get("/reports/defaulters")
def defaulters(as_of: date | None = None, section_id: int | None = None,
               min_balance: Decimal = Decimal("1"), format: str = Query(default="json", pattern="^(json|xlsx)$"),
               ctx: Ctx = Depends(require("fees.view"))):
    as_of = as_of or date.today()
    stmt = (select(FeeInvoice).where(FeeInvoice.campus_id == ctx.campus_id,
                                     FeeInvoice.status.in_(("unpaid", "partial")),
                                     FeeInvoice.due_date < as_of))
    if section_id:
        stmt = stmt.where(FeeInvoice.section_id == section_id)
    per: dict[int, dict] = {}
    for inv in ctx.db.scalars(stmt):
        overdue = svc.overdue_amount(ctx.db, inv, as_of)  # installment plans: only the due part
        if overdue <= 0:
            continue
        d = per.setdefault(inv.student_id, {"overdue": Decimal("0"), "vouchers": 0,
                                            "oldest_due": inv.due_date})
        d["overdue"] += overdue
        d["vouchers"] += 1
        d["oldest_due"] = min(d["oldest_due"], inv.due_date)
    out = []
    sts = {s.id: s for s in ctx.db.scalars(select(Student).where(Student.id.in_(per.keys())))} if per else {}
    for sid, d in per.items():
        if d["overdue"] < min_balance:
            continue
        st = sts[sid]
        enr = next((e for e in reversed(st.enrollments) if e.status == "active"), None)
        out.append({"student_id": sid, "full_name": st.full_name, "admission_no": st.admission_no,
                    "father_name": st.father_name, "parent_phone": st.parent_phone,
                    "section": enr.section.label if enr else None,
                    "overdue_amount": str(svc.q(d["overdue"])), "overdue_vouchers": d["vouchers"],
                    "oldest_due": d["oldest_due"], "days_overdue": (as_of - d["oldest_due"]).days})
    out.sort(key=lambda r: Decimal(r["overdue_amount"]), reverse=True)
    if format == "xlsx":
        _export_allowed(ctx)
        from app.services import export
        wb = export.workbook()
        rows = [[r["admission_no"], r["full_name"], r["father_name"], r["parent_phone"] or "",
                 r["section"] or "", r["overdue_vouchers"], r["oldest_due"], r["days_overdue"],
                 Decimal(r["overdue_amount"])] for r in out]
        export.add_sheet(wb, "Defaulters", ["Admission No", "Student", "Father", "Phone", "Class",
                                            "Vouchers", "Oldest due", "Days overdue", "Overdue"], rows,
                         subtitle=f"As of {as_of:%d-%m-%Y}", money_cols={8},
                         total_row=["Total", f"{len(out)} students", "", "", "", "", "", "",
                                    sum((r[-1] for r in rows), Decimal("0"))])
        audit_ctx(ctx, "export", "fee_report", None, f"Defaulters as of {as_of}")
        ctx.db.commit()
        return export.xlsx_response(wb, f"defaulters_{as_of}.xlsx")
    return {"as_of": as_of, "count": len(out),
            "total": str(svc.q(sum((Decimal(r["overdue_amount"]) for r in out), Decimal("0")))),
            "students": out}


@router.post("/reminders")
def send_reminders(section_id: int | None = None, ctx: Ctx = Depends(require("fees.edit"))):
    """Queue fee reminders (WhatsApp where consented, else SMS) for students with open dues."""
    from app.services.messaging import queue_for_student_guardians
    from app.services.fees import _profile
    school = _profile(ctx.db, ctx.campus_id).school_name
    stmt = select(FeeInvoice).where(FeeInvoice.campus_id == ctx.campus_id,
                                    FeeInvoice.status.in_(("unpaid", "partial")))
    if section_id:
        stmt = stmt.where(FeeInvoice.section_id == section_id)
    n = 0
    for inv in ctx.db.scalars(stmt):
        st = ctx.db.get(Student, inv.student_id)
        n += queue_for_student_guardians(
            ctx.db, st, "fee_reminder",
            {"student_name": st.full_name, "amount": f"{inv.balance:,.0f}",
             "due_date": inv.due_date.strftime("%d-%m-%Y"), "invoice_no": inv.invoice_no,
             "school_name": school},
            dedupe=f"fee_reminder:{inv.id}:{date.today()}", user_id=ctx.user.id,
            related_type="fee_invoice", related_id=inv.id)
    audit_ctx(ctx, "queue", "fee_reminder", None, f"Queued {n} fee reminders")
    ctx.db.commit()
    return {"queued": n}


