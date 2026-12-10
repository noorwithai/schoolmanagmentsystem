"""Printable documents: certificates, ID cards, result cards (single exam and annual),
date sheets, roll-number slips, admission forms, PTM notices and letters."""
from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    CondPageBreak,
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select

from app.core.config import get_settings
from app.models import (
    AcademicSession,
    Exam,
    ExamResult,
    GradingScale,
    IssuedDocument,
    SchoolClass,
    Section,
    Student,
    Subject,
)
from app.services.documents import fmt_date
from app.services.pdf import BRAND, NORMAL, SMALL, _profile, letterhead

GRID = colors.HexColor("#94a3b8")
SOFT = colors.HexColor("#e2f3f1")
MUTED = colors.HexColor("#64748b")
BODY = ParagraphStyle("body", parent=NORMAL, fontSize=12, leading=20, alignment=TA_JUSTIFY)
CERT_TITLE = ParagraphStyle("ct", parent=NORMAL, fontSize=20, leading=24, alignment=TA_CENTER,
                            textColor=BRAND, fontName="Helvetica-Bold", spaceAfter=6)
CENTER = ParagraphStyle("c", parent=SMALL, alignment=TA_CENTER)
LABEL = ParagraphStyle("lbl", parent=SMALL, textColor=MUTED)

REPORT_CARD_DEFAULTS = {"orientation": "portrait", "title": "Result Card", "show_photo": True,
                        "show_components": True, "show_subject_position": False, "show_gpa": True,
                        "show_class_position": True, "show_attendance": True, "show_grade_scale": True}


# ---------------------------------------------------------------- helpers
def _img(rel: str | None, w: float, h: float) -> Image | None:
    if not rel:
        return None
    path = get_settings().upload_dir / rel
    if not path.is_file():
        return None
    try:
        img = Image(str(path), width=w, height=h, kind="proportional")
        img.hAlign = "CENTER"
        return img
    except Exception:  # unreadable image: print without it rather than fail the document
        return None


def qr(url: str, size: float) -> Drawing:
    w = QrCodeWidget(url, barLevel="M")
    x0, y0, x1, y1 = w.getBounds()
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(w)
    return d


def verify_url(base_url: str, code: str) -> str:
    return f"{base_url.rstrip('/')}/verify/{code}"


def ordinal(n: int | None) -> str:
    if not n:
        return "—"
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _num(v) -> str:
    if v is None:
        return ""
    d = Decimal(v)
    return f"{d:.0f}" if d == d.to_integral() else f"{d.normalize():f}"


def _build(flow: list, pagesize=A4, margin_mm: float = 12, watermark: str | None = None,
           footer: bool = True) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=margin_mm * mm, rightMargin=margin_mm * mm,
                            topMargin=margin_mm * mm, bottomMargin=(margin_mm + 3) * mm)

    def on_page(c, d):
        c.saveState()
        if watermark:
            c.setFont("Helvetica-Bold", 54)
            c.setFillColor(colors.Color(0.86, 0.15, 0.15, alpha=0.12))
            c.translate(d.pagesize[0] / 2, d.pagesize[1] / 2)
            c.rotate(35)
            c.drawCentredString(0, 0, watermark)
            c.rotate(-35)
            c.translate(-d.pagesize[0] / 2, -d.pagesize[1] / 2)
        if footer:
            c.setFont("Helvetica", 7)
            c.setFillColor(MUTED)
            c.drawString(d.leftMargin, 7 * mm, f"Printed on {date.today():%d-%m-%Y}")
            c.drawRightString(d.pagesize[0] - d.rightMargin, 7 * mm, f"Page {d.page}")
        c.restoreState()

    doc.build(flow, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()


def signature_block(db, campus_id: int, labels: list[str], width: float, *, principal_index: int | None = None,
                    show_signature: bool = True, show_stamp: bool = True, height_mm: float = 15) -> Table:
    """Signature lines with captions; each line is separate, with a gap between them. The principal's
    uploaded signature sits on the principal's line and the school stamp to the right."""
    p, _ = _profile(db, campus_id)
    stamp = _img(p.stamp_path, 24 * mm, 24 * mm) if (p and show_stamp) else None
    inner = width - (28 * mm if stamp else 0)
    gap = 10 * mm
    n = len(labels)
    col = (inner - gap * (n - 1)) / n
    widths, top, names = [], [], []
    for i, label in enumerate(labels):
        if i:
            widths.append(gap)
            top.append("")
            names.append("")
        widths.append(col)
        sig = _img(p.principal_signature_path, 32 * mm, (height_mm - 2) * mm) if (
            i == principal_index and p and show_signature) else None
        top.append(sig or "")
        name = f"{label}<br/><font size=7.5>{escape(p.principal_name)}</font>" if (
            i == principal_index and p and p.principal_name) else label
        names.append(Paragraph(name, CENTER))
    t = Table([top, names], colWidths=widths, rowHeights=[height_mm * mm, None])
    t.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
                           ("VALIGN", (0, 1), (-1, 1), "TOP"), ("TOPPADDING", (0, 1), (-1, 1), 3),
                           *[("LINEABOVE", (i * 2, 1), (i * 2, 1), 0.6, colors.black) for i in range(n)],
                           ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    if stamp is None:
        return t
    outer = Table([[t, stamp]], colWidths=[inner, width - inner])
    outer.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
    return outer


def _kv(rows: list[tuple[str, str]], widths: tuple[float, ...], pad: float = 2.5) -> Table:
    """Label/value rows. With four widths the rows are laid out as two label/value pairs per line."""
    cells = [[Paragraph(k, LABEL), Paragraph(escape(str(v or "")), NORMAL)] for k, v in rows]
    if len(widths) == 4:
        cells = [cells[i] + (cells[i + 1] if i + 1 < len(cells) else ["", ""]) for i in range(0, len(cells), 2)]
    t = Table(cells, colWidths=widths)
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad)]))
    return t


# ---------------------------------------------------------------- certificates
def certificate_pdf(db, doc: IssuedDocument, base_url: str) -> bytes:
    d = doc.data
    page = landscape(A4) if d.get("orientation") == "landscape" else A4
    margin = float(d.get("margin_mm") or 18)
    width = page[0] - 2 * margin * mm
    flow = letterhead(db, doc.campus_id, "", width)
    meta = Table([[Paragraph(f"Serial No: <b>{escape(doc.serial_no)}</b>", SMALL),
                   Paragraph(f"Date of issue: <b>{fmt_date(doc.issued_on)}</b>", ParagraphStyle("r", parent=SMALL, alignment=2))]],
                 colWidths=[width / 2] * 2)
    flow += [meta, Spacer(1, 8 * mm), Paragraph(escape(doc.title), CERT_TITLE), Spacer(1, 6 * mm)]
    photo = _img(d.get("facts", {}).get("photo_path"), 26 * mm, 32 * mm) if doc.subject_type == "student" else None
    paras = [Paragraph(escape(p).replace("\n", "<br/>"), BODY) for p in d["body"].split("\n\n") if p.strip()]
    if photo:
        flow.append(Table([[photo]], colWidths=[width], style=[("ALIGN", (0, 0), (-1, -1), "RIGHT")]))
    for p in paras:
        flow += [p, Spacer(1, 4 * mm)]
    flow.append(Spacer(1, 14 * mm))
    flow.append(signature_block(db, doc.campus_id, ["Prepared by", "Principal"], width, principal_index=1,
                                show_signature=d.get("show_signature", True), show_stamp=d.get("show_stamp", True)))
    if d.get("show_qr", True):
        url = verify_url(base_url, doc.verification_code)
        flow += [Spacer(1, 8 * mm), Table([[qr(url, 22 * mm), Paragraph(
            f"Scan to verify this certificate, or open <b>{escape(url)}</b><br/>Verification code: "
            f"<b>{doc.verification_code}</b>", SMALL)]], colWidths=[26 * mm, width - 26 * mm],
            style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE")])]
    mark = "REVOKED" if doc.status == "revoked" else ("DUPLICATE" if doc.print_count > 1 else None)
    return _build(flow, page, margin, watermark=mark)


# ---------------------------------------------------------------- ID cards
CARD_W, CARD_H = 85.6 * mm, 54 * mm


def id_cards_pdf(db, campus_id: int, docs: list[IssuedDocument], base_url: str) -> bytes:
    p, _ = _profile(db, campus_id)
    school = p.school_name if p else "School"
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=A4)
    gap = 4 * mm
    x0 = (A4[0] - 2 * CARD_W - gap) / 2
    y_top = A4[1] - 12 * mm
    for i, doc in enumerate(docs):
        if i and i % 10 == 0:
            c.showPage()
        slot = i % 10
        x = x0 + (slot % 2) * (CARD_W + gap)
        y = y_top - (slot // 2 + 1) * CARD_H - (slot // 2) * 3 * mm
        _card(c, x, y, doc, school, p, base_url)
    if not docs:
        c.setFont("Helvetica", 10)
        c.drawString(20 * mm, A4[1] - 20 * mm, "No cards to print.")
    c.save()
    return buf.getvalue()


def _card(c, x: float, y: float, doc: IssuedDocument, school: str, prof, base_url: str) -> None:
    d = doc.data
    c.saveState()
    c.setStrokeColor(GRID)
    c.setLineWidth(0.5)
    c.roundRect(x, y, CARD_W, CARD_H, 3 * mm, stroke=1, fill=0)
    c.setFillColor(BRAND)
    c.roundRect(x, y + CARD_H - 11 * mm, CARD_W, 11 * mm, 3 * mm, stroke=0, fill=1)
    c.rect(x, y + CARD_H - 11 * mm, CARD_W, 4 * mm, stroke=0, fill=1)
    logo = prof.logo_path if prof else None
    tx = x + 3 * mm
    if logo and (get_settings().upload_dir / logo).is_file():
        try:
            c.drawImage(str(get_settings().upload_dir / logo), x + 2 * mm, y + CARD_H - 10 * mm, 9 * mm, 9 * mm,
                        preserveAspectRatio=True, mask="auto")
            tx = x + 12.5 * mm
        except Exception:
            pass
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(tx, y + CARD_H - 5.5 * mm, school[:44])
    c.setFont("Helvetica", 6.5)
    c.drawString(tx, y + CARD_H - 9 * mm, ("STUDENT IDENTITY CARD" if doc.doc_type == "student_id_card"
                                           else "EMPLOYEE IDENTITY CARD") + f"  ·  {d.get('session', '')}")
    # photo
    px, py, pw, ph = x + 3 * mm, y + 9 * mm, 20 * mm, 25 * mm
    c.setStrokeColor(GRID)
    c.rect(px, py, pw, ph, stroke=1, fill=0)
    photo = d.get("photo_path")
    drawn = False
    if photo and (get_settings().upload_dir / photo).is_file():
        try:
            c.drawImage(str(get_settings().upload_dir / photo), px, py, pw, ph, preserveAspectRatio=True,
                        mask="auto", anchor="c")
            drawn = True
        except Exception:
            pass
    if not drawn:
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 6)
        c.drawCentredString(px + pw / 2, py + ph / 2, "PHOTO")
    # details
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(x + 26 * mm, y + 37.5 * mm, (d.get("name") or "")[:32])
    if doc.doc_type == "student_id_card":
        lines = [("Father", d.get("father_name")), ("Class", d.get("class_name")),
                 ("Roll / Adm.", f"{d.get('roll_no') or '—'} / {d.get('admission_no')}"),
                 ("Date of birth", d.get("date_of_birth")), ("Blood group", d.get("blood_group") or "—"),
                 ("Emergency", d.get("phone"))]
    else:
        lines = [("Designation", d.get("designation")), ("Employee No", d.get("employee_no")),
                 ("CNIC", d.get("cnic") or "—"), ("Joined", d.get("joining_date")), ("Phone", d.get("phone"))]
    ly = y + 33.5 * mm
    for k, v in lines:
        c.setFont("Helvetica", 5.8)
        c.setFillColor(MUTED)
        c.drawString(x + 26 * mm, ly, k)
        c.setFillColor(colors.black)
        c.setFont("Helvetica", 6.6)
        c.drawString(x + 40 * mm, ly, str(v or "")[:26])
        ly -= 3.5 * mm
    renderPDF.draw(qr(verify_url(base_url, doc.verification_code), 15 * mm), c, x + CARD_W - 17 * mm, y + 2.5 * mm)
    c.setFont("Helvetica", 5.5)
    c.setFillColor(MUTED)
    c.drawString(x + 3 * mm, y + 5 * mm, f"No. {doc.serial_no}")
    c.drawString(x + 3 * mm, y + 2.5 * mm, f"Valid until {d.get('valid_until', '')}")
    if doc.status == "revoked":
        c.setFillColor(colors.red)
        c.setFont("Helvetica-Bold", 14)
        c.drawCentredString(x + CARD_W / 2, y + CARD_H / 2, "REVOKED")
    c.restoreState()


# ---------------------------------------------------------------- result cards
def _scale_key(bands, width: float) -> Table:
    cells = [Paragraph(f"<b>{escape(b.grade)}</b> {_num(b.min_percent)}%+", CENTER) for b in bands]
    t = Table([cells], colWidths=[width / max(len(cells), 1)] * len(cells))
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, GRID), ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc"))]))
    return t


def result_cards_pdf(db, exam: Exam, results: list[ExamResult], settings: dict, base_url: str) -> bytes:
    s = {**REPORT_CARD_DEFAULTS, **(settings or {})}
    page = landscape(A4) if s["orientation"] == "landscape" else A4
    width = page[0] - 24 * mm
    subjects = dict(db.execute(select(Subject.id, Subject.name)).all())
    session = db.get(AcademicSession, exam.session_id)
    bands = list(db.get(GradingScale, exam.grading_scale_id).bands)
    remarks_by_grade = {b.grade: b.remark for b in bands}
    papers = {p.id: p for p in exam.papers}
    flow: list = []
    for i, r in enumerate(results):
        if i:
            flow.append(PageBreak())
        st = db.get(Student, r.student_id)
        sec = db.get(Section, r.section_id)
        flow += letterhead(db, exam.campus_id, f"{escape(s['title'])} — {escape(exam.name)}", width)
        wide = s["orientation"] == "landscape"
        iw = width - (34 * mm if s["show_photo"] else 0)
        info = _kv([("Student name", st.full_name), ("Father name", st.father_name),
                    ("Class / section", sec.label if sec else ""), ("Roll No.", r.roll_no or "—"),
                    ("Admission No.", st.admission_no), ("Session", session.name if session else "")],
                   (30 * mm, iw / 2 - 30 * mm, 30 * mm, iw / 2 - 30 * mm) if wide else (32 * mm, iw - 32 * mm),
                   pad=1.5 if wide else 2.5)
        photo = _img(st.photo_path, 22 * mm if wide else 26 * mm, 27 * mm if wide else 32 * mm) if s["show_photo"] else None
        if s["show_photo"]:
            flow.append(Table([[info, photo or Paragraph("Photo", CENTER)]], colWidths=[width - 34 * mm, 34 * mm],
                              style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                     *([("BOX", (1, 0), (1, 0), 0.4, GRID)] if not photo else [])]))
        else:
            flow.append(info)
        flow.append(Spacer(1, 3 * mm if wide else 4 * mm))
        comps = s["show_components"] and any(papers[x.paper_id].practical_max or papers[x.paper_id].oral_max
                                             for x in r.subjects)
        head = ["Subject"] + (["Theory", "Practical", "Oral"] if comps else []) + ["Max", "Obtained", "%", "Grade"]
        head += ["Position"] if s["show_subject_position"] else []
        head += ["Status"]
        rows = [head]
        grace_used = False
        for x in r.subjects:
            p = papers[x.paper_id]
            obt = "ABS" if x.is_absent else _num(x.obtained) + ("*" if x.grace else "")
            grace_used = grace_used or bool(x.grace)
            row = [Paragraph(escape(subjects.get(x.subject_id, "")), SMALL)]
            if comps:
                row += [("—" if not p.theory_max else ("ABS" if x.is_absent else _num(x.theory))),
                        ("—" if not p.practical_max else ("ABS" if x.is_absent else _num(x.practical))),
                        ("—" if not p.oral_max else ("ABS" if x.is_absent else _num(x.oral)))]
            row += [_num(x.max_marks), obt, f"{x.percentage:.1f}", x.grade]
            row += [ordinal(x.subject_position)] if s["show_subject_position"] else []
            row += ["Absent" if x.is_absent else ("Pass" if x.passed else "Fail")]
            rows.append(row)
        total = ["Total"] + ([""] * 3 if comps else []) + [_num(r.total_max), _num(r.total_obtained),
                                                            f"{r.percentage:.2f}", r.grade]
        total += [""] if s["show_subject_position"] else []
        total += [r.result.title()]
        rows.append(total)
        n = len(head)
        first = 44 * mm
        t = Table(rows, colWidths=[first] + [(width - first) / (n - 1)] * (n - 1), repeatRows=1)
        style = [("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                 ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                 ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                 ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f8fafc"))]
        if wide:
            style += [("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]
        for ri, x in enumerate(r.subjects, start=1):
            if not x.passed:
                style.append(("TEXTCOLOR", (n - 1, ri), (n - 1, ri), colors.HexColor("#dc2626")))
        t.setStyle(TableStyle(style))
        flow.append(t)
        if grace_used:
            flow.append(Paragraph("* includes grace marks", SMALL))
        flow.append(Spacer(1, 3 * mm if wide else 4 * mm))
        summary = [("Percentage", f"{r.percentage:.2f}%"), ("Grade", r.grade)]
        if s["show_gpa"] and r.gpa is not None:
            summary.append(("GPA", f"{r.gpa:.2f}"))
        summary.append(("Section position", ordinal(r.section_position)))
        if s["show_class_position"]:
            summary.append(("Class position", ordinal(r.class_position)))
        summary.append(("Result", r.result.upper()))
        if s["show_attendance"]:
            att = (f"{_num(r.attendance_attended)} / {r.attendance_working} days "
                   f"({Decimal(r.attendance_attended) * 100 / r.attendance_working:.0f}%)"
                   if r.attendance_working else "Not recorded")
            summary.append(("Attendance", att))
        st_tbl = Table([[Paragraph(k, LABEL) for k, _ in summary],
                        [Paragraph(f"<b>{escape(v)}</b>", CENTER) for _, v in summary]],
                       colWidths=[width / len(summary)] * len(summary))
        st_tbl.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, BRAND), ("INNERGRID", (0, 0), (-1, -1), 0.3, GRID),
                                    ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("BACKGROUND", (0, 0), (-1, 0), SOFT)]))
        flow += [st_tbl, Spacer(1, 3 * mm if wide else 4 * mm)]
        tr = r.teacher_remarks or remarks_by_grade.get(r.grade) or ""
        pr = r.principal_remarks or ""
        tcell = [Paragraph("Class teacher's remarks", LABEL), Paragraph(escape(tr), NORMAL)]
        pcell = [Paragraph("Principal's remarks", LABEL), Paragraph(escape(pr), NORMAL)]
        if wide:  # side by side
            rem = Table([tcell + pcell], colWidths=[34 * mm, width / 2 - 34 * mm] * 2, rowHeights=[12 * mm])
        else:
            rem = Table([tcell, pcell], colWidths=[38 * mm, width - 38 * mm], rowHeights=[11 * mm, 11 * mm])
        rem.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, GRID), ("INNERGRID", (0, 0), (-1, -1), 0.3, GRID),
                                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        flow += [rem, Spacer(1, 3 * mm)]
        if s["show_grade_scale"]:
            flow += [_scale_key(bands, width), Spacer(1, 2 * mm)]
        url = verify_url(base_url, r.verification_code)
        note = Paragraph(f"Verify this result: <b>{escape(url)}</b> · code <b>{r.verification_code}</b>"
                         + ("" if exam.status == "published"
                            else "<br/><font color='#dc2626'>Provisional — the result is not published yet.</font>"), SMALL)
        labels = ["Class Teacher", "Principal", "Parent / Guardian"]
        if wide:  # QR beside the signatures, so the card stays on one landscape page
            qw = 92 * mm
            sig = signature_block(db, exam.campus_id, labels, width - qw - 6 * mm, principal_index=1, height_mm=12)
            ver = Table([[qr(url, 16 * mm), note]], colWidths=[19 * mm, qw - 19 * mm],
                        style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)])
            flow += [Spacer(1, 3 * mm), Table([[ver, sig]], colWidths=[qw + 6 * mm, width - qw - 6 * mm],
                                              style=[("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                                                     ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                                     ("RIGHTPADDING", (0, 0), (-1, -1), 0)])]
        else:
            flow += [Spacer(1, 6 * mm), signature_block(db, exam.campus_id, labels, width, principal_index=1),
                     Spacer(1, 3 * mm), Table([[qr(url, 18 * mm), note]], colWidths=[22 * mm, width - 22 * mm],
                                              style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE")])]
    if not results:
        flow.append(Paragraph("No results to print.", NORMAL))
    return _build(flow, page, 12, watermark=None if exam.status == "published" else "PROVISIONAL")


def annual_cards_pdf(db, campus_id: int, data: dict, students: list[dict], settings: dict) -> bytes:
    s = {**REPORT_CARD_DEFAULTS, **(settings or {})}
    page = landscape(A4) if s["orientation"] == "landscape" else A4
    width = page[0] - 24 * mm
    exams = data["exams"]
    cls = db.get(SchoolClass, data["class_id"])
    first_exam = db.get(Exam, int(exams[0]["id"]))
    session = db.get(AcademicSession, first_exam.session_id)
    flow: list = []
    for i, r in enumerate(students):
        if i:
            flow.append(PageBreak())
        st = db.get(Student, r["student_id"])
        sec = db.get(Section, r["section_id"])
        flow += letterhead(db, campus_id, f"Annual Result Card — {escape(session.name if session else '')}", width)
        info = _kv([("Student name", st.full_name), ("Father name", st.father_name),
                    ("Class / section", sec.label if sec else (cls.name if cls else "")), ("Roll No.", r["roll_no"] or "—"),
                    ("Admission No.", st.admission_no)], (32 * mm, width - 66 * mm))
        photo = _img(st.photo_path, 26 * mm, 32 * mm) if s["show_photo"] else None
        flow += [Table([[info, photo or ""]], colWidths=[width - 34 * mm, 34 * mm],
                       style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]),
                 Spacer(1, 4 * mm)]
        head = ["Subject"] + [f"{e['name']}\n({_num(e['weight'])}%)" for e in exams] + ["Weighted %", "Grade", "Status"]
        rows = [head]
        for sub in r["subjects"]:
            rows.append([Paragraph(escape(sub["subject"] or ""), SMALL)]
                        + [(f"{Decimal(sub['exams'][str(e['id'])]):.1f}" if str(e["id"]) in sub["exams"] else "—") for e in exams]
                        + [f"{Decimal(sub['percentage']):.1f}", sub["grade"], "Pass" if sub["passed"] else "Fail"])
        rows.append(["Overall"] + [(f"{Decimal(r['exam_percentages'][str(e['id'])]):.1f}"
                                    if str(e["id"]) in r["exam_percentages"] else "—") for e in exams]
                    + [f"{Decimal(r['percentage']):.2f}", r["grade"], r["result"].title()])
        n = len(head)
        t = Table(rows, colWidths=[44 * mm] + [(width - 44 * mm) / (n - 1)] * (n - 1), repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                               ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]))
        summary = [("Annual percentage", f"{Decimal(r['percentage']):.2f}%"), ("Grade", r["grade"]),
                   ("Class position", ordinal(r["class_position"])), ("Result", r["result"].upper())]
        st_tbl = Table([[Paragraph(k, LABEL) for k, _ in summary], [Paragraph(f"<b>{v}</b>", CENTER) for _, v in summary]],
                       colWidths=[width / len(summary)] * len(summary))
        st_tbl.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, BRAND), ("INNERGRID", (0, 0), (-1, -1), 0.3, GRID),
                                    ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("BACKGROUND", (0, 0), (-1, 0), SOFT)]))
        flow += [t, Spacer(1, 4 * mm), st_tbl,
                 Paragraph("Weighted % combines the exams by the weights shown. A paper a student did not sit is left "
                           "out and the other weights are scaled up.", SMALL),
                 Spacer(1, 14 * mm),
                 signature_block(db, campus_id, ["Class Teacher", "Principal", "Parent / Guardian"], width, principal_index=1)]
    if not students:
        flow.append(Paragraph("No results to print.", NORMAL))
    return _build(flow, page, 12)


# ---------------------------------------------------------------- date sheet & roll-number slips
def _paper_rows(papers, subjects: dict) -> list[list]:
    rows = [["Date", "Day", "Subject", "Time", "Max marks"]]
    for p in sorted(papers, key=lambda p: (p.paper_date or date.max, p.start_time or "")):
        rows.append([fmt_date(p.paper_date) if p.paper_date else "To be announced",
                     p.paper_date.strftime("%A") if p.paper_date else "", subjects.get(p.subject_id, ""),
                     f"{p.start_time or ''}–{p.end_time or ''}" if p.start_time else "", _num(p.total_max)])
    return rows


def _paper_table(rows: list[list], width: float, compact: bool = False) -> Table:
    t = Table(rows, colWidths=[width * 0.2, width * 0.16, width * 0.34, width * 0.18, width * 0.12], repeatRows=1)
    pad = 1.2 if compact else 3
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("FONTSIZE", (0, 0), (-1, -1), 8 if compact else 8.5),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad)]))
    return t


def date_sheet_pdf(db, exam: Exam, class_ids: list[int] | None) -> bytes:
    width = A4[0] - 24 * mm
    subjects = dict(db.execute(select(Subject.id, Subject.name)).all())
    classes = {c.id: c for c in db.scalars(select(SchoolClass).order_by(SchoolClass.display_order))}
    flow = letterhead(db, exam.campus_id, f"Date Sheet — {escape(exam.name)}", width)
    flow.append(Paragraph(f"{fmt_date(exam.start_date)} to {fmt_date(exam.end_date)}", CENTER))
    wanted = [cid for cid in classes if any(p.class_id == cid for p in exam.papers) and (not class_ids or cid in class_ids)]
    for cid in wanted:
        papers = [p for p in exam.papers if p.class_id == cid]
        flow.append(KeepTogether([Spacer(1, 4 * mm), Paragraph(f"<b>{escape(classes[cid].name)}</b>", NORMAL),
                                  Spacer(1, 1.5 * mm), _paper_table(_paper_rows(papers, subjects), width)]))
    flow += [Spacer(1, 6 * mm), Paragraph("Students must reach the examination hall 15 minutes before the paper starts "
                                          "and bring their roll number slip.", SMALL),
             Spacer(1, 12 * mm), signature_block(db, exam.campus_id, ["Controller of Examinations", "Principal"], width,
                                                 principal_index=1)]
    return _build(flow, A4, 12)


def roll_slips_pdf(db, exam: Exam, rows: list[tuple], instructions: str | None = None) -> bytes:
    """rows: (enrollment, student, section). Two slips per A4 page."""
    width = A4[0] - 24 * mm
    p, _ = _profile(db, exam.campus_id)
    subjects = dict(db.execute(select(Subject.id, Subject.name)).all())
    flow: list = []
    for i, (enr, st, sec) in enumerate(rows):
        if i and i % 2 == 0:
            flow.append(PageBreak())
        elif i:
            flow += [Spacer(1, 4 * mm), Table([[""]], colWidths=[width], style=[("LINEABOVE", (0, 0), (-1, -1), 0.6, GRID, None, (3, 3))]),
                     Spacer(1, 4 * mm)]
        head = Paragraph(f"<b>{escape(p.school_name if p else '')}</b><br/>Roll Number Slip — {escape(exam.name)}",
                         ParagraphStyle("h", parent=NORMAL, alignment=TA_CENTER, fontSize=11, leading=14, textColor=BRAND))
        iw = width - 28 * mm
        info = _kv([("Name", st.full_name), ("Roll No.", enr.roll_no or "—"), ("Father name", st.father_name),
                    ("Admission No.", st.admission_no), ("Class", sec.label)],
                   (24 * mm, iw / 2 - 24 * mm, 26 * mm, iw / 2 - 26 * mm), pad=1.5)
        photo = _img(st.photo_path, 20 * mm, 24 * mm)
        papers = [x for x in exam.papers if x.class_id == sec.class_id]
        slip = [head, Spacer(1, 2 * mm),
                Table([[info, photo or Paragraph("Paste<br/>photo", CENTER)]], colWidths=[width - 28 * mm, 28 * mm],
                      rowHeights=[26 * mm],
                      style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("VALIGN", (1, 0), (1, 0), "MIDDLE"),
                             *([("BOX", (1, 0), (1, 0), 0.4, GRID)] if not photo else [])]),
                Spacer(1, 2 * mm), _paper_table(_paper_rows(papers, subjects), width, compact=True), Spacer(1, 1.5 * mm),
                Paragraph(escape(instructions or "Bring this slip to every paper. Mobile phones are not allowed in the "
                                                 "examination hall."), SMALL),
                Spacer(1, 2 * mm), signature_block(db, exam.campus_id, ["Class Teacher", "Controller of Examinations"],
                                                   width, show_stamp=False, height_mm=10)]
        flow.append(KeepTogether(slip))
    if not rows:
        flow.append(Paragraph("No students to print.", NORMAL))
    return _build(flow, A4, 12, footer=False)


# ---------------------------------------------------------------- admission form
def admission_form_pdf(db, campus_id: int, st: Student | None) -> bytes:
    width = A4[0] - 24 * mm
    flow = letterhead(db, campus_id, "Admission Form", width)
    v = (lambda x: x) if st else (lambda x: "")
    enr = None
    if st:
        active = [e for e in st.enrollments if e.status == "active"] or st.enrollments
        enr = active[-1] if active else None
    sec = db.get(Section, enr.section_id) if enr else None
    pw = 30 * mm
    top = _kv([("Admission No.", v(st.admission_no) if st else ""), ("G.R. No.", v(st.gr_no) if st else ""),
               ("Admission date", fmt_date(st.admission_date) if st else ""),
               ("Class admitted to", sec.label if sec else "")], (36 * mm, width - 36 * mm - pw - 4 * mm))
    photo = _img(st.photo_path, 26 * mm, 32 * mm) if st else None
    box = Table([[photo or Paragraph("Affix recent<br/>photograph", CENTER)]], colWidths=[pw], rowHeights=[36 * mm],
                style=[("BOX", (0, 0), (-1, -1), 0.5, GRID), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")])
    flow += [Table([[top, box]], colWidths=[width - pw - 2 * mm, pw + 2 * mm],
                   style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]), Spacer(1, 3 * mm)]

    def section(title: str, rows: list[tuple[str, str]]):
        flow.append(Paragraph(f"<b>{title}</b>", ParagraphStyle("sec", parent=NORMAL, textColor=BRAND, spaceBefore=4)))
        t = Table([[Paragraph(k, LABEL), Paragraph(escape(str(val or "")), NORMAL)] for k, val in rows],
                  colWidths=[46 * mm, width - 46 * mm], rowHeights=[7.5 * mm] * len(rows))
        t.setStyle(TableStyle([("LINEBELOW", (1, 0), (1, -1), 0.4, GRID), ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
        flow.append(t)

    g = st.guardian_links[0].guardian if st and st.guardian_links else None
    section("Student information", [
        ("Full name", st.full_name if st else ""), ("Date of birth", fmt_date(st.date_of_birth) if st else ""),
        ("Gender", st.gender.title() if st else ""), ("B-Form No.", st.b_form_no if st else ""),
        ("Religion / nationality", f"{st.religion or ''} / {st.nationality}" if st else ""),
        ("Blood group", st.blood_group if st else ""), ("Address", st.address if st else ""),
        ("City", st.city if st else ""), ("Previous school", st.previous_school if st else "")])
    section("Parent / guardian", [
        ("Father name", st.father_name if st else ""), ("Mother name", st.mother_name if st else ""),
        ("Guardian", f"{g.full_name} ({st.guardian_links[0].relation})" if g else ""),
        ("Guardian CNIC", g.cnic if g else ""), ("Occupation", g.occupation if g else ""),
        ("Phone / WhatsApp", f"{st.parent_phone or ''} / {st.parent_whatsapp or ''}" if st else ""),
        ("Emergency contact", f"{st.emergency_contact_name or ''} {st.emergency_contact_phone or ''}" if st else "")])
    section("Medical information", [("Allergies / conditions", st.medical_info if st else "")])
    flow += [Spacer(1, 4 * mm), Paragraph(
        "I declare that the information given above is correct. I agree to abide by the rules of the school and to "
        "pay the dues on time.", SMALL), Spacer(1, 14 * mm),
        signature_block(db, campus_id, ["Parent / Guardian", "Admission Officer", "Principal"], width, principal_index=2,
                        show_signature=False, show_stamp=False)]
    return _build(flow, A4, 12)


# ---------------------------------------------------------------- PTM notice & letters
def ptm_notice_pdf(db, campus_id: int, rows: list[tuple], meeting_date: date, time_text: str, venue: str,
                   message: str) -> bytes:
    """rows: (enrollment, student, section). Two notices per page with a cut line."""
    width = A4[0] - 24 * mm
    p, _ = _profile(db, campus_id)
    flow: list = []
    for i, (enr, st, sec) in enumerate(rows):
        if i and i % 2 == 0:
            flow.append(PageBreak())
        elif i:
            flow += [Spacer(1, 6 * mm), Table([[""]], colWidths=[width], style=[("LINEABOVE", (0, 0), (-1, -1), 0.6, GRID, None, (3, 3))]),
                     Spacer(1, 6 * mm)]
        text = (f"Dear Parent / Guardian of <b>{escape(st.full_name)}</b> ({escape(sec.label)}, Roll No. {enr.roll_no or '—'}),"
                f"<br/><br/>You are cordially invited to the Parent-Teacher Meeting on <b>{meeting_date:%A, %d %B %Y}</b> "
                f"at <b>{escape(time_text)}</b> in <b>{escape(venue)}</b>.<br/><br/>{escape(message).replace(chr(10), '<br/>')}")
        flow.append(KeepTogether([
            Paragraph(f"<b>{escape(p.school_name if p else '')}</b>", ParagraphStyle("h", parent=NORMAL, alignment=TA_CENTER,
                                                                                    fontSize=13, leading=16, textColor=BRAND)),
            Paragraph("Parent-Teacher Meeting Notice", CENTER), Spacer(1, 4 * mm),
            Paragraph(text, ParagraphStyle("pt", parent=NORMAL, fontSize=10.5, leading=15)), Spacer(1, 12 * mm),
            signature_block(db, campus_id, ["Class Teacher", "Principal"], width, principal_index=1, show_stamp=False)]))
    if not rows:
        flow.append(Paragraph("No students to print.", NORMAL))
    return _build(flow, A4, 12, footer=False)


def letter_pdf(db, campus_id: int, *, ref_no: str | None, on: date, to: str | None, subject: str | None,
               body: str | None) -> bytes:
    width = A4[0] - 36 * mm
    flow = letterhead(db, campus_id, "", width)
    if any([ref_no, to, subject, body]):
        flow.append(Table([[Paragraph(f"Ref: {escape(ref_no or '')}", SMALL),
                            Paragraph(f"Date: {fmt_date(on)}", ParagraphStyle("r", parent=SMALL, alignment=2))]],
                          colWidths=[width / 2] * 2))
        flow.append(Spacer(1, 6 * mm))
        if to:
            flow += [Paragraph(escape(to).replace("\n", "<br/>"), NORMAL), Spacer(1, 5 * mm)]
        if subject:
            flow += [Paragraph(f"<b>Subject: {escape(subject)}</b>", NORMAL), Spacer(1, 4 * mm)]
        for para in (body or "").split("\n\n"):
            if para.strip():
                flow += [Paragraph(escape(para).replace("\n", "<br/>"),
                                   ParagraphStyle("lb", parent=NORMAL, fontSize=11, leading=16, alignment=TA_JUSTIFY)),
                         Spacer(1, 3 * mm)]
        flow += [Spacer(1, 12 * mm), signature_block(db, campus_id, ["Principal"], 60 * mm, principal_index=0)]
    else:
        flow.append(CondPageBreak(1))
    return _build(flow, A4, 18, footer=False)
