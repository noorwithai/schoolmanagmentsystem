"""Fee voucher (3 copies per page: Parent / School / Bank) and payment receipt PDFs."""
from __future__ import annotations

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, Spacer, Table, TableStyle

from app.models import FeeInvoice, FeePayment, SchoolProfile, Section, Student, User
from app.services.fees import ledger_balance
from app.services.pdf import BRAND, NORMAL, SMALL, build, letterhead, money
from sqlalchemy import select

COPIES = ("Parent Copy", "School Copy", "Bank Copy")


def _currency(db, campus_id: int) -> str:
    p = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id))
    return p.currency if p else "PKR"


def _voucher_column(ctx, inv: FeeInvoice, copy: str, width: float) -> list:
    db = ctx.db
    st = db.get(Student, inv.student_id)
    sec = db.get(Section, inv.section_id) if inv.section_id else None
    cur = _currency(db, ctx.campus_id)
    p = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    head = [
        Paragraph(f"<b>{p.school_name if p else 'School'}</b>", NORMAL),
        Paragraph(f"FEE VOUCHER — <font color='#0f766e'><b>{copy}</b></font>", SMALL),
        Spacer(1, 2 * mm),
    ]
    info = Table([
        ["Voucher #", inv.invoice_no], ["Student", st.full_name], ["Father", st.father_name],
        ["Adm. No", st.admission_no], ["Class", sec.label if sec else "-"],
        ["Month", inv.period], ["Issue", inv.issue_date.strftime("%d-%m-%Y")],
        ["Due date", inv.due_date.strftime("%d-%m-%Y")],
    ], colWidths=[22 * mm, width - 22 * mm])
    info.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7.5),
                              ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 1), ("TOPPADDING", (0, 0), (-1, -1), 1)]))
    lines = [["Description", "Amount"]]
    for it in inv.items:
        lines.append([it.description, f"{it.amount:,.2f}"])
    if inv.discount_amount > 0:
        lines.append(["Less: discount", f"-{inv.discount_amount:,.2f}"])
    if inv.fine_amount > 0:
        lines.append(["Late fine", f"{inv.fine_amount:,.2f}"])
    if inv.paid_amount > 0:
        lines.append(["Less: received", f"-{inv.paid_amount:,.2f}"])
    lines.append([f"Payable ({cur})", f"{inv.balance:,.2f}"])
    other = ledger_balance(db, st.id) - inv.balance
    if other > 0:
        lines.append(["Previous arrears", f"{other:,.2f}"])
        lines.append([f"Total payable ({cur})", f"{inv.balance + other:,.2f}"])
    t = Table(lines, colWidths=[width - 26 * mm, 26 * mm])
    t.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2f3f1")),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
    ]))
    late = (f"After due date a late fine of {cur} {p.late_fee_per_day}/day applies."
            if p and p.late_fee_per_day else "Please pay before the due date.")
    return [*head, info, Spacer(1, 2 * mm), t, Spacer(1, 2 * mm), Paragraph(late, SMALL),
            Spacer(1, 10 * mm), Paragraph("_________________<br/>Cashier / Bank stamp", SMALL)]


def _voucher_page(ctx, inv: FeeInvoice) -> list:
    page_w = landscape(A4)[0] - 16 * mm
    col_w = page_w / 3 - 4 * mm
    cols = [_voucher_column(ctx, inv, c, col_w) for c in COPIES]
    t = Table([cols], colWidths=[page_w / 3] * 3)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LINEAFTER", (0, 0), (1, 0), 0.6, colors.grey, None, (3, 3)),
                           ("LEFTPADDING", (0, 0), (-1, -1), 2 * mm),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 2 * mm)]))
    return [t]


def voucher_pdf(ctx, inv: FeeInvoice) -> bytes:
    return build(_voucher_page(ctx, inv), landscape(A4), margins_mm=8)


def bulk_vouchers_pdf(ctx, invoices: list[FeeInvoice]) -> bytes:
    flow: list = []
    for i, inv in enumerate(invoices):
        if i:
            flow.append(PageBreak())
        flow += _voucher_page(ctx, inv)
    return build(flow, landscape(A4), margins_mm=8)


def receipt_pdf(ctx, pay: FeePayment) -> bytes:
    db = ctx.db
    width = A4[0] - 20 * mm
    st = db.get(Student, pay.student_id)
    cashier = db.get(User, pay.received_by_id) if pay.received_by_id else None
    cur = _currency(db, ctx.campus_id)
    flow = letterhead(db, ctx.campus_id, "FEE RECEIPT" + (" — REVERSED" if pay.status == "reversed" else ""),
                      width)
    info = Table([
        ["Receipt No", pay.receipt_no, "Date", pay.paid_on.strftime("%d-%m-%Y")],
        ["Student", st.full_name, "Admission No", st.admission_no],
        ["Father", st.father_name, "Method", pay.method.title()],
        ["Reference", pay.reference or "-", "Received by", cashier.full_name if cashier else "-"],
    ], colWidths=[28 * mm, width / 2 - 28 * mm, 28 * mm, width / 2 - 28 * mm])
    info.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9),
                              ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                              ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                              ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1"))]))
    rows = [["Voucher", "Month", "Applied"]]
    for a in pay.allocations:
        if a.invoice_id is None:  # part of the advance later paid back to the family
            rows.append(["Advance refunded", "", money(a.amount, cur)])
            continue
        inv = db.get(FeeInvoice, a.invoice_id)
        rows.append([inv.invoice_no, inv.period, money(a.amount, cur)])
    applied = sum((a.amount for a in pay.allocations), start=0)
    if pay.amount - applied > 0:
        rows.append(["Advance (kept as credit)", "", money(pay.amount - applied, cur)])
    rows.append(["Total received", "", money(pay.amount, cur)])
    t = Table(rows, colWidths=[width * 0.5, width * 0.2, width * 0.3])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2f3f1")),
                           ("ALIGN", (2, 0), (2, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                           ("TEXTCOLOR", (0, -1), (-1, -1), BRAND)]))
    bal = ledger_balance(db, st.id)
    flow += [info, Spacer(1, 5 * mm), t, Spacer(1, 4 * mm),
             Paragraph(f"Outstanding balance after this receipt: <b>{money(bal, cur)}</b>"
                       if bal >= 0 else f"Advance credit: <b>{money(-bal, cur)}</b>", NORMAL)]
    if pay.status == "reversed":
        flow.append(Paragraph(f"<font color='red'>This payment was reversed: {pay.reversal_reason}</font>",
                              NORMAL))
    flow += [Spacer(1, 15 * mm), Paragraph("This is a computer-generated receipt.", SMALL)]
    return build(flow, A4)
