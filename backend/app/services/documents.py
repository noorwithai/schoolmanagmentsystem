"""Certificates and ID cards: default wording, facts about the person, issuing with a
serial number and QR verification code, revocation, and public verification."""
from __future__ import annotations

from datetime import UTC, date, datetime
import re
from string import Formatter

from fastapi import HTTPException
from sqlalchemy import select

from app.models import (
    AcademicSession,
    DocumentTemplate,
    Employee,
    Exam,
    ExamResult,
    IssuedDocument,
    SchoolClass,
    SchoolProfile,
    Section,
    Student,
)
from app.models.documents import CERTIFICATE_TYPES, DOC_TITLES, SERIAL_PREFIX
from app.services.common import next_number
from app.services.exams import new_code

CONDUCTS = ("excellent", "very good", "good", "satisfactory")

DEFAULT_TEMPLATES: dict[str, tuple[str, str]] = {
    "slc": ("School Leaving Certificate",
            "This is to certify that {student_name}, {son_daughter} of {father_name}, was a student of "
            "{school_name} under Admission No. {admission_no} (G.R. No. {gr_no}). {He_She} was admitted on "
            "{admission_date} and left the school on {leaving_date} while studying in {class_name}.\n\n"
            "According to the school admission register {his_her} date of birth is {date_of_birth} "
            "({date_of_birth_words}).\n\nReason for leaving: {leaving_reason}. {dues_status} "
            "{His_Her} conduct during {his_her} stay at the school was {conduct}.\n\n"
            "We wish {him_her} every success in the future."),
    "character": ("Character Certificate",
                  "This is to certify that {student_name}, {son_daughter} of {father_name}, Admission No. "
                  "{admission_no}, has been a student of {school_name} from {admission_date} {to_date}, "
                  "{studying_phrase} {class_name}.\n\nTo the best of my knowledge {he_she} bears a {conduct} "
                  "moral character. {He_She} has not taken part in any activity against the discipline of "
                  "the school.\n\nI wish {him_her} success in life."),
    "bonafide": ("Bonafide Certificate",
                 "This is to certify that {student_name}, {son_daughter} of {father_name}, is a bonafide "
                 "student of {school_name}. {He_She} is presently studying in {class_name} (Roll No. "
                 "{roll_no}) in the academic session {session}, under Admission No. {admission_no}.\n\n"
                 "{His_Her} date of birth according to the school record is {date_of_birth}.\n\n"
                 "This certificate is issued on request for the purpose of {purpose}."),
    "experience": ("Experience Certificate",
                   "This is to certify that {employee_name}, {son_daughter} of {father_name}{cnic_phrase}, "
                   "has served {school_name} as {designation} from {joining_date} {to_date} "
                   "({service_length}).\n\nDuring this period {he_she} performed {his_her} duties with "
                   "dedication and {his_her} conduct was {conduct}.{leaving_phrase}\n\n"
                   "We wish {him_her} every success in {his_her} future career."),
}

PLACEHOLDERS = {
    "student": ["student_name", "father_name", "mother_name", "admission_no", "gr_no", "b_form_no",
                "date_of_birth", "date_of_birth_words", "admission_date", "leaving_date", "leaving_reason",
                "class_name", "roll_no", "session", "slc_no", "dues_status", "to_date", "studying_phrase"],
    "employee": ["employee_name", "father_name", "cnic", "cnic_phrase", "designation", "department",
                 "qualification", "joining_date", "leaving_date", "to_date", "service_length",
                 "leaving_phrase"],
    "common": ["school_name", "campus_name", "today", "conduct", "purpose", "he_she", "He_She", "his_her",
               "His_Her", "him_her", "son_daughter"],
}

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven",
         "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]
_ORD = {"One": "First", "Two": "Second", "Three": "Third", "Five": "Fifth", "Eight": "Eighth",
        "Nine": "Ninth", "Twelve": "Twelfth"}


def _words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return _ONES[n // 100] + " Hundred" + (" and " + _words(n % 100) if n % 100 else "")
    return _words(n // 1000) + " Thousand" + (" " + _words(n % 1000) if n % 1000 else "")


def _ordinal(n: int) -> str:
    w = _words(n)
    head, _, last = w.rpartition("-")
    last = _ORD.get(last, (last[:-1] + "ieth") if last.endswith("y") else last + "th")
    return f"{head}-{last}" if head else last


def date_in_words(d: date) -> str:
    return f"{_ordinal(d.day)} {d.strftime('%B')} {_words(d.year)}"


def fmt_date(d: date | None, pattern: str = "DD-MM-YYYY") -> str:
    if d is None:
        return ""
    dd, mm, yy = f"{d.day:02d}", f"{d.month:02d}", f"{d.year}"
    return {"YYYY-MM-DD": f"{yy}-{mm}-{dd}", "DD/MM/YYYY": f"{dd}/{mm}/{yy}",
            "MM/DD/YYYY": f"{mm}/{dd}/{yy}"}.get(pattern, f"{dd}-{mm}-{yy}")


def _pronouns(gender: str) -> dict:
    f = (gender or "").lower() == "female"
    p = {"he_she": "she" if f else "he", "his_her": "her" if f else "his", "him_her": "her" if f else "him",
         "son_daughter": "daughter" if f else "son"}
    return {**p, "He_She": p["he_she"].title(), "His_Her": p["his_her"].title()}


def ensure_templates(db, campus_id: int) -> None:
    have = set(db.scalars(select(DocumentTemplate.doc_type).where(DocumentTemplate.campus_id == campus_id)))
    for t, (title, body) in DEFAULT_TEMPLATES.items():
        if t not in have:
            db.add(DocumentTemplate(campus_id=campus_id, doc_type=t, title=title, body=body))
    db.flush()


def template(db, campus_id: int, doc_type: str) -> DocumentTemplate:
    ensure_templates(db, campus_id)
    return db.scalar(select(DocumentTemplate).where(DocumentTemplate.campus_id == campus_id,
                                                    DocumentTemplate.doc_type == doc_type))


class _Safe(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def render(body: str, facts: dict) -> str:
    # only plain {name} fields; attribute/index access is dropped so templates cannot reach objects
    safe = "".join(lit.replace("{", "{{").replace("}", "}}") + ("{" + f + "}" if f and f.isidentifier() else "")
                   for lit, f, _, _ in Formatter().parse(body))
    text = safe.format_map(_Safe({k: ("" if v is None else str(v)) for k, v in facts.items()}))
    if not facts.get("father_name"):  # no father's name on record: drop the ", son of ," clause instead of a blank
        text = _NO_FATHER.sub("", text)
    return text


_NO_FATHER = re.compile(r",?\s*\b(?:son|daughter|s/o|d/o)\s+of\s*(?:—|-)?\s*(?=[,.])", re.IGNORECASE)


def check_template(body: str) -> None:
    try:
        fields = [f for _, f, _, _ in Formatter().parse(body) if f]
    except ValueError:
        raise HTTPException(422, "Unbalanced { } in the template text") from None
    known = set(PLACEHOLDERS["student"] + PLACEHOLDERS["employee"] + PLACEHOLDERS["common"])
    bad = sorted({f for f in fields if f not in known})
    if bad:
        raise HTTPException(422, f"Unknown placeholder(s): {', '.join('{' + b + '}' for b in bad)}")


def _profile(db, campus_id: int) -> SchoolProfile | None:
    return db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id))


def _latest_enrollment(st: Student):
    active = [e for e in st.enrollments if e.status == "active"]
    return active[-1] if active else (st.enrollments[-1] if st.enrollments else None)


def student_facts(db, st: Student, *, conduct: str = "good", purpose: str = "") -> dict:
    from app.services.fees import ledger_balance
    prof = _profile(db, st.campus_id)
    df = prof.date_format if prof else "DD-MM-YYYY"
    enr = _latest_enrollment(st)
    sec = db.get(Section, enr.section_id) if enr else None
    sess = db.get(AcademicSession, enr.session_id) if enr else None
    balance = ledger_balance(db, st.id)
    left = st.status != "active"
    return {
        **_pronouns(st.gender), "student_name": st.full_name, "father_name": st.father_name,
        "mother_name": st.mother_name or "", "admission_no": st.admission_no, "gr_no": st.gr_no,
        "b_form_no": st.b_form_no or "", "date_of_birth": fmt_date(st.date_of_birth, df),
        "date_of_birth_words": date_in_words(st.date_of_birth), "admission_date": fmt_date(st.admission_date, df),
        "leaving_date": fmt_date(st.leaving_date, df), "leaving_reason": st.leaving_reason or "—",
        "class_name": sec.label if sec else "", "roll_no": (enr.roll_no if enr and enr.roll_no else "—"),
        "session": sess.name if sess else "", "slc_no": st.slc_no or "",
        "dues_status": "All school dues have been cleared." if balance <= 0
        else f"Outstanding dues: {prof.currency if prof else 'PKR'} {balance:,.2f}.",
        "to_date": f"to {fmt_date(st.leaving_date, df)}" if left and st.leaving_date else "till date",
        "studying_phrase": "last studying in" if left else "presently studying in",
        "school_name": prof.school_name if prof else "", "campus_name": "",
        "today": fmt_date(date.today(), df), "conduct": conduct, "purpose": purpose or "official use",
        "photo_path": st.photo_path, "_balance": str(balance),
    }


def _service_length(start: date, end: date) -> str:
    months = (end.year - start.year) * 12 + end.month - start.month - (1 if end.day < start.day else 0)
    y, m = divmod(max(months, 0), 12)
    parts = ([f"{y} year{'s' if y != 1 else ''}"] if y else []) + ([f"{m} month{'s' if m != 1 else ''}"] if m else [])
    return " ".join(parts) or "less than a month"


def employee_facts(db, emp: Employee, *, conduct: str = "good", purpose: str = "") -> dict:
    prof = _profile(db, emp.campus_id)
    df = prof.date_format if prof else "DD-MM-YYYY"
    left = emp.status != "active" and emp.leaving_date
    end = emp.leaving_date if left else date.today()
    return {
        **_pronouns(emp.gender), "employee_name": emp.full_name, "father_name": emp.father_name or "",
        "cnic": emp.cnic or "", "cnic_phrase": f", CNIC No. {emp.cnic}" if emp.cnic else "",
        "designation": emp.designation, "department": emp.department or "",
        "qualification": emp.qualification or "", "joining_date": fmt_date(emp.joining_date, df),
        "leaving_date": fmt_date(emp.leaving_date, df),
        "to_date": f"to {fmt_date(emp.leaving_date, df)}" if left else "till date",
        "service_length": _service_length(emp.joining_date, end),
        "leaving_phrase": (f" {_pronouns(emp.gender)['He_She']} left the school on "
                           f"{fmt_date(emp.leaving_date, df)} of {_pronouns(emp.gender)['his_her']} own accord."
                           if emp.status == "resigned" and emp.leaving_date else ""),
        "school_name": prof.school_name if prof else "", "campus_name": "",
        "today": fmt_date(date.today(), df), "conduct": conduct, "purpose": purpose or "official use",
        "photo_path": emp.photo_path,
    }


def _serial(db, campus_id: int, doc_type: str, on: date) -> str:
    n = next_number(db, campus_id, f"doc:{doc_type}:{on.year}")
    return f"{SERIAL_PREFIX[doc_type]}-{on.year}-{n:04d}"


def _new(db, campus_id: int, doc_type: str, subject_type: str, subject_id: int, title: str, data: dict,
         user_id: int | None, serial: str | None = None) -> IssuedDocument:
    today = date.today()
    doc = IssuedDocument(campus_id=campus_id, doc_type=doc_type, serial_no=serial or _serial(db, campus_id, doc_type, today),
                         subject_type=subject_type, subject_id=subject_id, title=title, issued_on=today,
                         verification_code=new_code(), data=data, issued_by_id=user_id)
    db.add(doc)
    db.flush()
    return doc


def issue_certificate(db, *, campus_id: int, doc_type: str, student: Student | None = None,
                      employee: Employee | None = None, conduct: str, purpose: str | None,
                      allow_outstanding: bool, user_id: int) -> IssuedDocument:
    if doc_type not in CERTIFICATE_TYPES:
        raise HTTPException(422, "Unknown certificate type")
    if doc_type == "experience":
        if employee is None:
            raise HTTPException(422, "Choose an employee")
        facts = employee_facts(db, employee, conduct=conduct, purpose=purpose or "")
        subject_type, subject_id = "employee", employee.id
    else:
        if student is None:
            raise HTTPException(422, "Choose a student")
        db.refresh(student, with_for_update=True)  # one SLC per student even with two clerks
        facts = student_facts(db, student, conduct=conduct, purpose=purpose or "")
        subject_type, subject_id = "student", student.id
        if doc_type == "bonafide" and student.status != "active":
            raise HTTPException(409, "A bonafide certificate is only for a student currently on the roll")
        if doc_type == "slc":
            if student.status == "active":
                raise HTTPException(409, "Withdraw the student first; the leaving date and reason go on the SLC")
            if db.scalar(select(IssuedDocument.id).where(
                    IssuedDocument.doc_type == "slc", IssuedDocument.subject_id == student.id,
                    IssuedDocument.campus_id == campus_id, IssuedDocument.status == "issued")):
                raise HTTPException(409, "An SLC has already been issued; reprint it from the register "
                                         "(a reprint is marked as such) or revoke it first")
            if float(facts["_balance"]) > 0 and not allow_outstanding:
                raise HTTPException(409, f"The student has outstanding fees ({facts['_balance']}). Clear them, "
                                         "or issue anyway with permission to approve fees.")
            if not student.slc_no:
                student.slc_no = f"SLC-{(student.leaving_date or date.today()).year}-" \
                                 f"{next_number(db, campus_id, 'slc'):04d}"
            facts["slc_no"] = student.slc_no
    tpl = template(db, campus_id, doc_type)
    body = render(tpl.body, facts)
    data = {"body": body, "facts": {k: v for k, v in facts.items() if not k.startswith("_")},
            "orientation": tpl.orientation, "margin_mm": tpl.margin_mm, "show_qr": tpl.show_qr,
            "show_stamp": tpl.show_stamp, "show_signature": tpl.show_signature}
    serial = None
    if doc_type == "slc":  # the SLC keeps the number written in the student record
        serial = student.slc_no
        if db.scalar(select(IssuedDocument.id).where(IssuedDocument.campus_id == campus_id,
                                                     IssuedDocument.serial_no == serial)):
            serial = f"{student.slc_no}-R{next_number(db, campus_id, 'slc:reissue')}"
    return _new(db, campus_id, doc_type, subject_type, subject_id, tpl.title, data, user_id, serial)


def issue_student_cards(db, campus_id: int, students: list[Student], session: AcademicSession,
                        user_id: int) -> list[IssuedDocument]:
    """One card per student per session; printing again reuses the card (same serial and QR)."""
    prof = _profile(db, campus_id)
    df = prof.date_format if prof else "DD-MM-YYYY"
    existing = {d.subject_id: d for d in db.scalars(select(IssuedDocument).where(
        IssuedDocument.campus_id == campus_id, IssuedDocument.doc_type == "student_id_card",
        IssuedDocument.status == "issued", IssuedDocument.subject_id.in_([s.id for s in students])))
        if d.data.get("session_id") == session.id} if students else {}
    out = []
    for st in students:
        if st.id in existing:
            out.append(existing[st.id])
            continue
        enr = _latest_enrollment(st)
        sec = db.get(Section, enr.section_id) if enr else None
        data = {"session_id": session.id, "session": session.name, "name": st.full_name,
                "father_name": st.father_name, "class_name": sec.label if sec else "",
                "roll_no": enr.roll_no if enr else None, "admission_no": st.admission_no,
                "date_of_birth": fmt_date(st.date_of_birth, df), "blood_group": st.blood_group or "",
                "phone": st.emergency_contact_phone or st.parent_phone or "",
                "valid_until": fmt_date(session.end_date, df), "photo_path": st.photo_path}
        out.append(_new(db, campus_id, "student_id_card", "student", st.id, DOC_TITLES["student_id_card"],
                        data, user_id))
    return out


def issue_employee_cards(db, campus_id: int, emps: list[Employee], session: AcademicSession,
                         user_id: int) -> list[IssuedDocument]:
    prof = _profile(db, campus_id)
    df = prof.date_format if prof else "DD-MM-YYYY"
    existing = {d.subject_id: d for d in db.scalars(select(IssuedDocument).where(
        IssuedDocument.campus_id == campus_id, IssuedDocument.doc_type == "employee_id_card",
        IssuedDocument.status == "issued", IssuedDocument.subject_id.in_([e.id for e in emps])))
        if d.data.get("session_id") == session.id} if emps else {}
    out = []
    for e in emps:
        if e.id in existing:
            out.append(existing[e.id])
            continue
        data = {"session_id": session.id, "session": session.name, "name": e.full_name,
                "designation": e.designation, "employee_no": e.employee_no, "cnic": e.cnic or "",
                "phone": e.phone or "", "joining_date": fmt_date(e.joining_date, df),
                "valid_until": fmt_date(session.end_date, df), "photo_path": e.photo_path}
        out.append(_new(db, campus_id, "employee_id_card", "employee", e.id, DOC_TITLES["employee_id_card"],
                        data, user_id))
    return out


def revoke(db, doc: IssuedDocument, reason: str) -> None:
    db.refresh(doc, with_for_update=True)
    if doc.status == "revoked":
        raise HTTPException(409, "Already revoked")
    doc.status, doc.revoked_reason, doc.revoked_at = "revoked", reason, datetime.now(UTC)


def verify(db, code: str) -> dict:
    """Public lookup behind the QR code. Shows only what is printed on the document itself."""
    code = (code or "").strip().upper()
    doc = db.scalar(select(IssuedDocument).where(IssuedDocument.verification_code == code))
    if doc is not None:
        prof = _profile(db, doc.campus_id)
        facts = doc.data.get("facts", doc.data)
        name = facts.get("student_name") or facts.get("employee_name") or facts.get("name")
        return {"found": True, "kind": "document", "status": "valid" if doc.status == "issued" else "revoked",
                "document": doc.title, "serial_no": doc.serial_no, "issued_on": doc.issued_on, "name": name,
                "father_name": facts.get("father_name"),
                "detail": facts.get("class_name") or facts.get("designation"),
                "revoked_reason": doc.revoked_reason if doc.status == "revoked" else None,
                "school_name": prof.school_name if prof else None}
    r = db.scalar(select(ExamResult).where(ExamResult.verification_code == code))
    if r is not None:
        exam = db.get(Exam, r.exam_id)
        prof = _profile(db, exam.campus_id)
        if exam.status != "published":
            return {"found": True, "kind": "result", "status": "not_published",
                    "school_name": prof.school_name if prof else None}
        st = db.get(Student, r.student_id)
        cls = db.get(SchoolClass, r.class_id)
        return {"found": True, "kind": "result", "status": "valid", "document": f"Result card — {exam.name}",
                "issued_on": exam.published_at.date() if exam.published_at else None, "name": st.full_name,
                "father_name": st.father_name, "detail": cls.name if cls else None,
                "percentage": str(r.percentage), "grade": r.grade, "result": r.result,
                "school_name": prof.school_name if prof else None}
    return {"found": False}
