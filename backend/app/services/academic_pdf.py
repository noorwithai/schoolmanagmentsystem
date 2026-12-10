"""Printable academic documents: weekly timetables (class, teacher, room), the daily
substitution sheet, the school diary, student monitoring sheets (weekly / monthly, at least
20 rows, chosen date columns) and inspection checklists and reports."""
from __future__ import annotations

from datetime import date
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, Spacer, Table, TableStyle
from sqlalchemy import select

from app.models import Employee, Section, Subject
from app.models.homework import KIND_LABELS, Homework
from app.models.inspection import Inspection, InspectionTemplate
from app.models.timetable import WEEKDAYS, BellPeriod
from app.services.document_pdf import GRID, LABEL, MUTED, SOFT, _build, signature_block
from app.services.pdf import BRAND, NORMAL, SMALL, _profile, letterhead
from app.services.urdu import UrduParagraph, has_urdu

TINY = ParagraphStyle("tiny", parent=SMALL, fontSize=7, leading=8.5, alignment=TA_CENTER)
CELL = ParagraphStyle("cell", parent=SMALL, fontSize=7.8, leading=9.5, alignment=TA_CENTER)
HEAD = ParagraphStyle("head", parent=NORMAL, fontSize=11, leading=14, fontName="Helvetica-Bold")
SUBHEAD = ParagraphStyle("sub", parent=SMALL, textColor=MUTED)
RATING_TEXT = {"good": "G", "fair": "F", "poor": "P", "absent": "A"}


def compact_head(db, campus_id: int, title: str, subtitle: str, width: float) -> list:
    p, _ = _profile(db, campus_id)
    name = p.school_name if p else ""
    t = Table([[Paragraph(f"<b>{escape(name)}</b>", ParagraphStyle("n", parent=NORMAL, textColor=BRAND, fontSize=12)),
                Paragraph(f"<b>{escape(title)}</b><br/><font color='#64748b' size='8'>{escape(subtitle)}</font>",
                          ParagraphStyle("t", parent=NORMAL, alignment=2))]],
              colWidths=[width * 0.45, width * 0.55])
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 1, BRAND), ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    return [t, Spacer(1, 3 * mm)]


# ---------------------------------------------------------------- timetable
def timetable_pdf(db, campus_id: int, session_name: str, pages: list[dict], bell: list[BellPeriod],
                  days: list[int]) -> bytes:
    """pages: [{title, subtitle, entries: [{weekday, period_id, line1, line2}]}] - one A4 landscape page each."""
    page = landscape(A4)
    width = page[0] - 20 * mm
    flow: list = []
    day_w = 24 * mm
    slot_w = (width - day_w) / max(len(bell), 1)
    for i, pg in enumerate(pages):
        if i:
            flow.append(PageBreak())
        flow += compact_head(db, campus_id, pg["title"], f"{pg['subtitle']} · Session {session_name}", width)
        cells = {(e["weekday"], e["period_id"]): e for e in pg["entries"]}
        header = [Paragraph("<b>Day</b>", CELL)] + [
            # narrow break/assembly columns put the times on separate lines so nothing breaks mid-word
            Paragraph(f"<b>{escape(b.label)}</b><br/>{b.start_time}–{b.end_time}" if b.kind == "period"
                      else f"<b>{escape(b.label)}</b><br/>{b.start_time}<br/>{b.end_time}", TINY) for b in bell]
        rows = [header]
        style = [("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BACKGROUND", (0, 1), (0, -1), colors.HexColor("#f8fafc"))]
        for r, d in enumerate(days, start=1):
            row = [Paragraph(f"<b>{WEEKDAYS[d]}</b>", CELL)]
            for c, b in enumerate(bell, start=1):
                if b.kind != "period":
                    row.append(Paragraph(escape(b.label) if r == 1 else "", TINY))
                    style.append(("BACKGROUND", (c, r), (c, r), colors.HexColor("#f1f5f9")))
                    continue
                e = cells.get((d, b.id))
                row.append(Paragraph(f"<b>{escape(e['line1'])}</b><br/><font size='6.8' color='#475569'>"
                                     f"{escape(e.get('line2') or '')}</font>", CELL) if e else "")
            rows.append(row)
        for c, b in enumerate(bell, start=1):  # breaks and assembly span the week
            if b.kind != "period" and len(days) > 1:
                style.append(("SPAN", (c, 1), (c, len(days))))
        widths = [day_w] + [(slot_w * 0.7 if b.kind != "period" else slot_w) for b in bell]
        scale = (width - day_w) / sum(widths[1:])
        widths = [day_w] + [w * scale for w in widths[1:]]
        t = Table(rows, colWidths=widths, rowHeights=[11 * mm] + [min(20 * mm, 150 * mm / max(len(days), 1))] * len(days))
        t.setStyle(TableStyle(style))
        flow.append(t)
        if pg.get("footer"):
            flow += [Spacer(1, 2 * mm), Paragraph(escape(pg["footer"]), SUBHEAD)]
    if not pages:
        flow.append(Paragraph("Nothing to print.", NORMAL))
    return _build(flow, page, 10)


def substitution_pdf(db, campus_id: int, board: dict) -> bytes:
    width = A4[0] - 24 * mm
    flow = letterhead(db, campus_id, f"Substitution (Arrangement) Sheet — {board['date']:%A %d-%m-%Y}", width)
    flow.append(Paragraph("Absent / on leave: " + (", ".join(escape(n) for n in board["absent"]) or "none"), NORMAL))
    flow.append(Spacer(1, 3 * mm))
    rows = [["Period", "Time", "Class", "Subject", "Absent teacher", "Substitute", "Signature"]]
    for p in board["periods"]:
        rows.append([p["period"], p["time"], p["section"], Paragraph(escape(p["subject"]), SMALL),
                     Paragraph(escape(p["absent_teacher"]), SMALL), Paragraph(escape(p["substitute"] or "—"), SMALL), ""])
    if len(rows) == 1:
        rows.append(["", "", "No periods need a substitute.", "", "", "", ""])
    t = Table(rows, colWidths=[18 * mm, 24 * mm, 24 * mm, 28 * mm, 32 * mm, 32 * mm, width - 158 * mm], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 1), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 1), (-1, -1), 5)]))
    flow += [t, Spacer(1, 14 * mm), signature_block(db, campus_id, ["Prepared by", "Vice Principal", "Principal"],
                                                    width, principal_index=2, show_stamp=False, height_mm=10)]
    return _build(flow, A4, 12)


# ---------------------------------------------------------------- diary
def _work(h: Homework):
    if h.language == "ur" or has_urdu(h.title) or has_urdu(h.details):
        return [UrduParagraph(h.title, size=10.5), UrduParagraph(h.details, size=10)]
    return [Paragraph(f"<b>{escape(h.title)}</b>", SMALL),
            Paragraph(escape(h.details).replace("\n", "<br/>"), SMALL)]


def diary_pdf(db, campus_id: int, section: Section, days: list[tuple[date, list[Homework]]]) -> bytes:
    """One page per day: every subject's homework, classwork and plans, with signature spaces."""
    width = A4[0] - 24 * mm
    names = dict(db.execute(select(Subject.id, Subject.name)).all())
    teachers = dict(db.execute(select(Employee.id, Employee.full_name)).all())
    flow: list = []
    for i, (on, items) in enumerate(days):
        if i:
            flow.append(PageBreak())
        flow += letterhead(db, campus_id, "School Diary", width)
        flow.append(Paragraph(f"<b>Class:</b> {escape(section.label)} &nbsp;&nbsp; <b>Date:</b> {on:%A, %d-%m-%Y}", NORMAL))
        flow.append(Spacer(1, 3 * mm))
        rows = [["Subject", "Type", "Work", "Due"]]
        for h in items:
            rows.append([Paragraph(escape(names.get(h.subject_id) or "General"), SMALL),
                         Paragraph(KIND_LABELS[h.kind] + (f"<br/><font color='#64748b' size='7'>{escape(teachers.get(h.employee_id, ''))}</font>"
                                                          if h.employee_id else ""), SMALL),
                         _work(h), f"{h.due_date:%d-%m-%Y}" if h.due_date else "—"])
        if len(rows) == 1:
            rows.append(["", "", Paragraph("No homework recorded for this day.", SMALL), ""])
        t = Table(rows, colWidths=[30 * mm, 30 * mm, width - 82 * mm, 22 * mm], repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                               ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 1), (-1, -1), 4),
                               ("BOTTOMPADDING", (0, 1), (-1, -1), 6)]))
        flow.append(t)
        flow.append(Spacer(1, 4 * mm))
        notes = Table([[Paragraph("Teacher's note", LABEL), ""], [Paragraph("Parent's note", LABEL), ""]],
                      colWidths=[30 * mm, width - 30 * mm], rowHeights=[14 * mm, 14 * mm])
        notes.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, GRID), ("INNERGRID", (0, 0), (-1, -1), 0.3, GRID),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        flow += [notes, Spacer(1, 12 * mm),
                 signature_block(db, campus_id, ["Class Teacher", "Parent / Guardian"], width,
                                 show_stamp=False, show_signature=False, height_mm=8)]
    if not days:
        flow.append(Paragraph("Nothing to print.", NORMAL))
    return _build(flow, A4, 12)


# ---------------------------------------------------------------- monitoring sheets
def _date_head(d: date, many: bool, frequency: str = "daily") -> Paragraph:
    """Column heading for a sheet date. A month of daily columns is narrow, so it gets a two-letter
    weekday and the day number (the month is in the sheet heading)."""
    if frequency == "monthly":
        return Paragraph(f"{d:%b}<br/>{d:%Y}", TINY)
    if frequency == "weekly":
        return Paragraph(f"Week of<br/>{d:%d/%m}", TINY)
    return Paragraph(f"{d:%a}"[:2] + f"<br/>{d:%d}" if many else f"{d:%a}<br/>{d:%d/%m}", TINY)


def _sheet_widths(width: float, lead: list[float], n: int, remarks: float = 40 * mm) -> list[float]:
    """Widths for lead columns, n date columns and a remarks column that always fit the page:
    date columns get what is left after the lead columns and remarks (remarks shrink to 20 mm first)."""
    fixed = sum(lead)
    if n:
        col = (width - fixed - remarks) / n
        if col < 8 * mm:  # many dates: give remarks less room before squeezing the date columns
            remarks = 20 * mm
            col = (width - fixed - remarks) / n
        remarks = width - fixed - col * n
        return lead + [col] * n + [remarks]
    return lead + [width - fixed]


def monitoring_sheet_pdf(db, campus_id: int, section: Section, title: str, category_label: str,
                         students: list[tuple[str, str]], dates: list[date], filled: dict | None,
                         min_rows: int = 20) -> bytes:
    """students: (roll, name). filled: {row_index: {date: rating}} or None for a blank sheet."""
    page = landscape(A4)
    width = page[0] - 20 * mm
    flow = compact_head(db, campus_id, title, f"{section.label} · {category_label} · "
                        f"{dates[0]:%d-%m-%Y} to {dates[-1]:%d-%m-%Y}" if dates else section.label, width)
    rows_n = max(min_rows, len(students))
    many = len(dates) > 12
    head = ["#", "Roll", "Student name"] + [_date_head(d, many) for d in dates] + ["Remarks"]
    data = [head]
    for i in range(rows_n):
        roll, name = students[i] if i < len(students) else ("", "")
        marks = []
        for d in dates:
            v = (filled or {}).get(i, {}).get(d)
            marks.append(RATING_TEXT.get(v, "") if v else "")
        data.append([str(i + 1), roll, Paragraph(escape(name), SMALL), *marks, ""])
    t = Table(data, colWidths=_sheet_widths(width, [8 * mm, 12 * mm, (44 if many else 52) * mm], len(dates)),
              rowHeights=[10 * mm] + [6.2 * mm] * rows_n, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("FONTSIZE", (0, 0), (-1, -1), 8), ("ALIGN", (3, 1), (-2, -1), "CENTER"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 1), (-1, -1), 1),
                           ("BOTTOMPADDING", (0, 1), (-1, -1), 1),
                           ("LEFTPADDING", (3, 0), (-2, -1), 1), ("RIGHTPADDING", (3, 0), (-2, -1), 1)]))
    flow += [t, Spacer(1, 2 * mm),
             Paragraph("Key: G = good, F = fair, P = poor, A = absent / not available", SUBHEAD),
             Spacer(1, 8 * mm),
             signature_block(db, campus_id, ["Class Teacher", "Inspected by", "Principal"], width,
                             principal_index=2, show_stamp=False, height_mm=8)]
    return _build(flow, page, 10)


def inspection_sheet_pdf(db, campus_id: int, template: InspectionTemplate, subject_line: str,
                         dates: list[date]) -> bytes:
    """Blank checklist: items down the side, one column per date, remarks and signatures."""
    page = landscape(A4)
    width = page[0] - 20 * mm
    flow = compact_head(db, campus_id, f"{template.name} — monitoring sheet",
                        f"{subject_line} · {dates[0]:%d-%m-%Y} to {dates[-1]:%d-%m-%Y}" if dates else subject_line, width)
    items = [i for i in template.items if i.is_active]
    many = len(dates) > 12
    head = ["#", "Item", "Scale"] + [_date_head(d, many, template.frequency) for d in dates] + ["Remarks"]
    data = [head]
    for n, it in enumerate(items, start=1):
        scale = "Yes / No" if it.kind == "yes_no" else ("%" if it.kind == "percent" else f"0–{it.max_score}")
        data.append([str(n), Paragraph(escape(it.label), SMALL), scale] + [""] * len(dates) + [""])
    data.append(["", Paragraph("<b>Total / initials</b>", SMALL), ""] + [""] * len(dates) + [""])
    t = Table(data, colWidths=_sheet_widths(width, [8 * mm, (50 if many else 70) * mm, 16 * mm], len(dates)),
              rowHeights=[10 * mm] + [9 * mm] * (len(items) + 1), repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("FONTSIZE", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f8fafc")),
                           ("LEFTPADDING", (3, 0), (-2, -1), 1), ("RIGHTPADDING", (3, 0), (-2, -1), 1)]))
    flow += [t, Spacer(1, 4 * mm), Paragraph("General remarks:", LABEL), Spacer(1, 12 * mm),
             signature_block(db, campus_id, ["Teacher", "Inspector", "Principal"], width,
                             principal_index=2, show_stamp=False, height_mm=8)]
    return _build(flow, page, 10)


def inspection_report_pdf(db, campus_id: int, insp: Inspection, template: InspectionTemplate,
                          subject_line: str, inspector: str) -> bytes:
    width = A4[0] - 24 * mm
    flow = letterhead(db, campus_id, f"{template.name} — Report", width)
    flow.append(Paragraph(f"<b>Date:</b> {insp.inspection_date:%d-%m-%Y} &nbsp; {escape(subject_line)} "
                          f"&nbsp; <b>Inspected by:</b> {escape(inspector)}", NORMAL))
    flow.append(Spacer(1, 3 * mm))
    items = {i.id: i for i in template.items}
    rows = [["#", "Item", "Score", "Out of", "Remark"]]
    for n, s in enumerate(insp.scores, start=1):
        it = items.get(s.item_id)
        if it is None:
            continue
        val = "N/A" if s.score is None else ("Yes" if it.kind == "yes_no" and s.score == 1 else
                                              "No" if it.kind == "yes_no" else f"{s.score.normalize():f}")
        rows.append([str(n), Paragraph(escape(it.label), SMALL), val,
                     "—" if it.kind == "yes_no" else str(it.max_score), Paragraph(escape(s.remark or ""), SMALL)])
    rows.append(["", Paragraph("<b>Overall</b>", SMALL), f"{insp.percent}%" if insp.percent is not None else "—", "", ""])
    t = Table(rows, colWidths=[8 * mm, 80 * mm, 18 * mm, 16 * mm, width - 122 * mm], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("ALIGN", (2, 0), (3, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]))
    flow += [t, Spacer(1, 4 * mm)]
    if insp.remarks:
        flow += [Paragraph("<b>Remarks</b>", SMALL), Paragraph(escape(insp.remarks).replace("\n", "<br/>"), NORMAL)]
    flow += [Spacer(1, 14 * mm), signature_block(db, campus_id, ["Teacher", "Inspector", "Principal"], width,
                                                 principal_index=2, height_mm=10)]
    return _build(flow, A4, 12)


def performance_pdf(db, campus_id: int, rows: list[dict], start: date, end: date) -> bytes:
    page = landscape(A4)
    width = page[0] - 20 * mm
    flow = compact_head(db, campus_id, "Teacher Performance Report", f"{start:%d-%m-%Y} to {end:%d-%m-%Y}", width)

    def f(v, suffix="%"):
        return "—" if v is None else f"{v:g}{suffix}"
    data = [["Teacher", "Designation", "Inspections", "Inspection avg", "Syllabus", "Punctuality",
             "Late", "Absent", "Leave", "Evaluation", "Homework given"]]
    for r in rows:
        data.append([Paragraph(escape(r["name"]), SMALL), Paragraph(escape(r["designation"]), SMALL), r["inspections"],
                     f(r["inspection_avg"]), f(r["syllabus_avg"]), f(r["punctuality"]), r["late"], r["absent"],
                     r["leave"], f(r["evaluation"]), r["homework_given"]])
    t = Table(data, colWidths=[50 * mm, 36 * mm] + [(width - 86 * mm) / 9] * 9, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("FONTSIZE", (0, 0), (-1, -1), 8), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("ALIGN", (2, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    flow += [t, Spacer(1, 3 * mm),
             Paragraph("Punctuality = on-time days ÷ (on-time + late days). Syllabus is the average of the "
                       "syllabus items scored in inspections. Evaluation is the latest in the period.", SUBHEAD)]
    return _build(flow, page, 10)

