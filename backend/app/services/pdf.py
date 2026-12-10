"""PDF documents (ReportLab): shared letterhead + printable registers/receipts."""
from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select

from app.core.config import get_settings
from app.models import Campus, SchoolProfile

STATUS_CODE = {"present": "P", "absent": "A", "leave": "L", "late": "Lt", "half_day": "H/D",
               "holiday": "Hol"}
BRAND = colors.HexColor("#0f766e")
_styles = getSampleStyleSheet()
H_TITLE = ParagraphStyle("t", parent=_styles["Title"], fontSize=16, leading=19, spaceAfter=0,
                         textColor=BRAND)
H_SUB = ParagraphStyle("s", parent=_styles["Normal"], fontSize=8.5, leading=11,
                       alignment=1, textColor=colors.HexColor("#475569"))
H_DOC = ParagraphStyle("d", parent=_styles["Heading2"], fontSize=12, alignment=1, spaceBefore=4,
                       spaceAfter=4)
SMALL = ParagraphStyle("sm", parent=_styles["Normal"], fontSize=8, leading=10)
NORMAL = ParagraphStyle("n", parent=_styles["Normal"], fontSize=9.5, leading=13)


def money(v: Decimal | int | float, currency: str = "PKR") -> str:
    return f"{currency} {Decimal(v):,.2f}"


def _profile(db, campus_id: int) -> tuple[SchoolProfile | None, Campus | None]:
    return (db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id)),
            db.get(Campus, campus_id))


def letterhead(db, campus_id: int, title: str, width: float) -> list:
    p, campus = _profile(db, campus_id)
    name = p.school_name if p else "Sunlight Model School"
    contact = " | ".join(x for x in [p.address if p else None, p.phone if p else None,
                                     p.email if p else None] if x)
    flow: list = []
    logo = None
    if p and p.logo_path:
        path = get_settings().upload_dir / p.logo_path
        if path.is_file():
            logo = Image(str(path), width=16 * mm, height=16 * mm)
    text = [Paragraph(name, H_TITLE)]
    if p and p.tagline:
        text.append(Paragraph(p.tagline, H_SUB))
    if contact:
        text.append(Paragraph(contact, H_SUB))
    if campus and campus.name != name:
        text.append(Paragraph(f"Campus: {campus.name}", H_SUB))
    t = Table([[logo or "", text, ""]], colWidths=[20 * mm, width - 40 * mm, 20 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("LINEBELOW", (0, 0), (-1, 0), 1.2, BRAND),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    flow += [t, Paragraph(title, H_DOC)]
    return flow


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(colors.HexColor("#64748b"))
    canvas.drawString(doc.leftMargin, 8 * mm, f"Printed on {date.today().strftime('%d-%m-%Y')}")
    canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 8 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build(flow: list, pagesize=A4, margins_mm: float = 10) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=margins_mm * mm,
                            rightMargin=margins_mm * mm, topMargin=margins_mm * mm,
                            bottomMargin=(margins_mm + 4) * mm)
    doc.build(flow, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


def signature_row(labels: list[str], width: float) -> Table:
    t = Table([["" for _ in labels], labels], colWidths=[width / len(labels)] * len(labels),
              rowHeights=[14 * mm, 6 * mm])
    t.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("FONTSIZE", (0, 1), (-1, 1), 8),
                           *[("LINEABOVE", (i, 1), (i, 1), 0.6, colors.black) for i in range(len(labels))],
                           ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12)]))
    return t


def attendance_register_pdf(ctx, data: dict, from_day: int, to_day: int, blank: bool) -> bytes:
    page = landscape(A4)
    width = page[0] - 20 * mm
    flow = letterhead(ctx.db, ctx.campus_id,
                      f"Attendance Register — {data['section']} — {data['month_name']} {data['year']}",
                      width)
    days = list(range(from_day, to_day + 1))
    header = ["#", "Roll", "Student Name", "Father Name"] + [str(d) for d in days] + ["P", "A", "L", "%"]
    rows = [header]
    for i, s in enumerate(data["students"], 1):
        marks = [] if blank else [STATUS_CODE.get(s["days"].get(str(d), ""), "") for d in days]
        if blank:
            marks = ["" for _ in days]
        tot = s["totals"]
        rows.append([i, s["roll_no"] or "", Paragraph(s["full_name"], SMALL),
                     Paragraph(s["father_name"], SMALL), *marks,
                     "" if blank else tot["present"] + tot["late"],
                     "" if blank else tot["absent"], "" if blank else tot["leave"],
                     "" if blank or s["percentage"] is None else f"{s['percentage']:.0f}"])
    for _ in range(max(0, 20 - len(data["students"]))) if blank else []:
        rows.append([len(rows), "", "", "", *["" for _ in days], "", "", "", ""])
    fixed = 8 * mm + 10 * mm + 38 * mm + 34 * mm + 4 * 9 * mm
    day_w = max(5 * mm, (width - fixed) / max(len(days), 1))
    col_w = [8 * mm, 10 * mm, 38 * mm, 34 * mm] + [day_w] * len(days) + [9 * mm] * 4
    t = Table(rows, colWidths=col_w, repeatRows=1)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94a3b8")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2f3f1")),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("ALIGN", (4, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (4, 0), (-1, -1), 1), ("RIGHTPADDING", (4, 0), (-1, -1), 1),
    ]
    for idx, d in enumerate(days):
        col = 4 + idx
        if d in data["sundays"] or str(d) in data["holidays"]:
            style.append(("BACKGROUND", (col, 1), (col, -1), colors.HexColor("#f1f5f9")))
    t.setStyle(TableStyle(style))
    flow += [t, Spacer(1, 4 * mm),
             Paragraph("Legend: P = Present, A = Absent, L = Leave, Lt = Late, H/D = Half day, "
                       "Hol = Holiday. Shaded columns are Sundays/holidays. "
                       "Percentage counts late as present and half day as 0.5.", SMALL),
             Spacer(1, 6 * mm), signature_row(["Class Teacher", "Checked By", "Principal"], width)]
    return build(flow, page)
