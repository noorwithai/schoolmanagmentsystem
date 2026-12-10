"""PDFs for accounts and payroll: payment/receipt vouchers, income & expenditure
statements and salary slips. Shares the school letterhead with every other document."""
from __future__ import annotations

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

from app.models import Employee, FinanceCategory, FinanceEntry, MoneyAccount, PayrollRun, Payslip, User
from app.services.fees import _profile
from app.services.pdf import BRAND, NORMAL, SMALL, build, letterhead, money, signature_row

GRID = colors.HexColor("#cbd5e1")
HEAD = colors.HexColor("#e2f3f1")
WIDTH = A4[0] - 20 * mm


def _cur(db, campus_id: int) -> str:
    return _profile(db, campus_id).currency or "PKR"


def _kv_table(rows: list[list[str]]) -> Table:
    t = Table(rows, colWidths=[30 * mm, WIDTH / 2 - 30 * mm, 30 * mm, WIDTH / 2 - 30 * mm])
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                           ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                           ("GRID", (0, 0), (-1, -1), 0.4, GRID)]))
    return t


def entry_voucher_pdf(db, e: FinanceEntry) -> bytes:
    cur = _cur(db, e.campus_id)
    acct = db.get(MoneyAccount, e.account_id) if e.account_id else None
    cat = db.get(FinanceCategory, e.category_id) if e.category_id else None
    by = db.get(User, e.created_by_id) if e.created_by_id else None
    title = {"RV": "RECEIPT VOUCHER", "PV": "PAYMENT VOUCHER", "TV": "TRANSFER VOUCHER",
             "JV": "JOURNAL VOUCHER"}.get(e.voucher_no[:2], "VOUCHER")
    if e.status == "reversed":
        title += " — REVERSED"
    amount = e.amount_in if e.amount_in > 0 else e.amount_out
    flow = letterhead(db, e.campus_id, title, WIDTH)
    flow += [_kv_table([
        ["Voucher No", e.voucher_no, "Date", e.entry_date.strftime("%d-%m-%Y")],
        ["Account", acct.name if acct else "Non-cash adjustment", "Category", cat.name if cat else "-"],
        ["Received from" if e.amount_in > 0 else "Paid to", e.party or "-", "Method", (e.method or "-").title()],
        ["Reference", e.reference or "-", "Entered by", by.full_name if by else "-"],
    ]), Spacer(1, 5 * mm)]
    t = Table([["Description", "Amount"], [Paragraph(e.description, NORMAL), money(amount, cur)]],
              colWidths=[WIDTH * 0.72, WIDTH * 0.28])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), HEAD),
                           ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                           ("FONTNAME", (1, 1), (1, 1), "Helvetica-Bold")]))
    flow += [t]
    if e.status == "reversed":
        flow.append(Paragraph(f"<font color='red'>Reversed: {e.reversal_reason}</font>", NORMAL))
    flow += [Spacer(1, 22 * mm), signature_row(["Prepared by", "Checked by", "Approved by",
                                                "Received by"], WIDTH)]
    return build(flow, A4)


def statement_pdf(db, campus_id: int, data: dict, title: str) -> bytes:
    cur = _cur(db, campus_id)
    flow = letterhead(db, campus_id, title, WIDTH)
    flow.append(Paragraph(f"Period: {data['start']:%d-%m-%Y} to {data['end']:%d-%m-%Y} "
                          "(cash basis; transfers and balance accounts excluded)", SMALL))
    flow.append(Spacer(1, 4 * mm))
    rows: list[list] = [["INCOME", ""]]
    rows += [[r["name"], money(r["amount"], cur)] for r in data["income"]] or [["No income recorded", ""]]
    rows.append(["Total income", money(data["total_income"], cur)])
    rows.append(["EXPENDITURE", ""])
    rows += [[r["name"], money(r["amount"], cur)] for r in data["expenses"]] or [["No expenses recorded", ""]]
    rows.append(["Total expenditure", money(data["total_expenses"], cur)])
    label = "Surplus" if data["surplus"] >= 0 else "Deficit"
    rows.append([f"{label} for the period", money(data["surplus"], cur)])
    n_inc = len(data["income"]) or 1
    i_total, e_head = 1 + n_inc, 2 + n_inc
    e_total = e_head + (len(data["expenses"]) or 1) + 1
    t = Table(rows, colWidths=[WIDTH * 0.7, WIDTH * 0.3])
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, GRID), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("BACKGROUND", (0, 0), (-1, 0), HEAD), ("BACKGROUND", (0, e_head), (-1, e_head), HEAD),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTNAME", (0, e_head), (-1, e_head), "Helvetica-Bold"),
        ("FONTNAME", (0, i_total), (-1, i_total), "Helvetica-Bold"),
        ("FONTNAME", (0, e_total), (-1, e_total), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("TEXTCOLOR", (0, -1), (-1, -1), BRAND),
        ("LINEABOVE", (0, -1), (-1, -1), 1.2, BRAND)]))
    flow += [t, Spacer(1, 22 * mm), signature_row(["Accountant", "Principal", "Owner"], WIDTH)]
    return build(flow, A4)


def payslip_pdf(db, slip: Payslip) -> bytes:
    cur = _cur(db, slip.campus_id)
    emp = db.get(Employee, slip.employee_id)
    run = db.get(PayrollRun, slip.run_id)
    status = "" if run.status == "approved" else " — DRAFT (NOT APPROVED)"
    flow = letterhead(db, slip.campus_id, f"SALARY SLIP — {run.period}{status}", WIDTH)
    flow += [_kv_table([
        ["Slip No", slip.slip_no, "Employee No", emp.employee_no],
        ["Name", emp.full_name, "Designation", slip.designation or "-"],
        ["CNIC", emp.cnic or "-", "Joining date", emp.joining_date.strftime("%d-%m-%Y")],
        ["Days in month", str(slip.days_in_period), "Days employed", str(slip.employed_days)],
        ["Present", f"{slip.present_days:g}", "Absent / Leave", f"{slip.absent_days} / {slip.leave_days}"],
        ["Late arrivals", str(slip.late_days), "Half days", str(slip.half_days)],
    ]), Spacer(1, 5 * mm)]
    earn = [x for x in slip.lines if x.kind == "earning"]
    ded = [x for x in slip.lines if x.kind == "deduction"]
    n = max(len(earn), len(ded))
    rows = [["Earnings", "Amount", "Deductions", "Amount"]]
    for i in range(n):
        e = earn[i] if i < len(earn) else None
        d = ded[i] if i < len(ded) else None
        rows.append([Paragraph(e.description, SMALL) if e else "", money(e.amount, cur) if e else "",
                     Paragraph(d.description, SMALL) if d else "", money(d.amount, cur) if d else ""])
    rows.append(["Gross salary", money(slip.gross_amount, cur), "Total deductions", money(slip.deduction_amount, cur)])
    t = Table(rows, colWidths=[WIDTH * 0.32, WIDTH * 0.18, WIDTH * 0.32, WIDTH * 0.18])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), HEAD),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("ALIGN", (3, 0), (3, -1), "RIGHT"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]))
    net = Table([["NET SALARY", money(slip.net_amount, cur)],
                 ["Paid", money(slip.paid_amount, cur)],
                 ["Outstanding", money(slip.outstanding, cur)]], colWidths=[WIDTH * 0.7, WIDTH * 0.3])
    net.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                             ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, 0), 11),
                             ("TEXTCOLOR", (0, 0), (-1, 0), BRAND), ("FONTSIZE", (0, 1), (-1, -1), 9)]))
    flow += [t, Spacer(1, 4 * mm), net]
    if slip.remarks:
        flow += [Spacer(1, 3 * mm), Paragraph(f"Remarks: {slip.remarks}", SMALL)]
    flow += [Spacer(1, 20 * mm), signature_row(["Accountant", "Principal", "Employee"], WIDTH),
             Spacer(1, 4 * mm), Paragraph("This is a computer-generated salary slip.", SMALL)]
    return build(flow, A4)
