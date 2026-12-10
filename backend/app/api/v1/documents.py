"""Document & certificate generator: certificate wording templates, issuing with serial numbers
and QR verification, the issued register (reprint / revoke), ID cards, admission forms,
PTM notices, letterheads, and the public verification lookup."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.api.deps import Ctx, require
from app.api.v1.exams import base_url
from app.core.database import get_db
from app.models import DocumentTemplate, Employee, IssuedDocument, Section, Student, User
from app.models.documents import CERTIFICATE_TYPES, DOC_TITLES, DOC_TYPES
from app.services import documents as svc
from app.services.common import apply_changes, audit_ctx, paginate

router = APIRouter(prefix="/documents", tags=["documents"])
public = APIRouter(tags=["verify"])


def _pdf(data: bytes, name: str) -> Response:
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


def _employee(ctx: Ctx, employee_id: int) -> Employee:
    e = ctx.db.get(Employee, employee_id)
    if e is None or e.campus_id != ctx.campus_id or e.deleted_at:
        raise HTTPException(404, "Employee not found")
    return e


# ---------------------------------------------------------------- templates
class TemplateIn(BaseModel):
    title: str = Field(min_length=3, max_length=150)
    body: str = Field(min_length=20, max_length=6000)
    orientation: str = Field(default="portrait", pattern="^(portrait|landscape)$")
    margin_mm: int = Field(default=18, ge=8, le=40)
    show_qr: bool = True
    show_stamp: bool = True
    show_signature: bool = True


def _tpl_out(t: DocumentTemplate) -> dict:
    return {"doc_type": t.doc_type, "title": t.title, "body": t.body, "orientation": t.orientation,
            "margin_mm": t.margin_mm, "show_qr": t.show_qr, "show_stamp": t.show_stamp,
            "show_signature": t.show_signature, "is_default": t.body == svc.DEFAULT_TEMPLATES[t.doc_type][1]}


@router.get("/templates")
def list_templates(ctx: Ctx = Depends(require("documents.view"))):
    svc.ensure_templates(ctx.db, ctx.campus_id)
    rows = ctx.db.scalars(select(DocumentTemplate).where(DocumentTemplate.campus_id == ctx.campus_id))
    order = {t: i for i, t in enumerate(CERTIFICATE_TYPES)}
    ctx.db.commit()
    return {"templates": sorted((_tpl_out(t) for t in rows), key=lambda t: order.get(t["doc_type"], 99)),
            "placeholders": svc.PLACEHOLDERS}


@router.put("/templates/{doc_type}")
def put_template(doc_type: str, body: TemplateIn, ctx: Ctx = Depends(require("settings.edit"))):
    if doc_type not in CERTIFICATE_TYPES:
        raise HTTPException(404, "Unknown certificate type")
    svc.check_template(body.body)
    t = svc.template(ctx.db, ctx.campus_id, doc_type)
    diff = apply_changes(t, body.model_dump())
    if diff:
        audit_ctx(ctx, "update", "document_template", t.id, f"{DOC_TITLES[doc_type]} template", diff)
    ctx.db.commit()
    return _tpl_out(t)


@router.post("/templates/{doc_type}/reset")
def reset_template(doc_type: str, ctx: Ctx = Depends(require("settings.edit"))):
    if doc_type not in CERTIFICATE_TYPES:
        raise HTTPException(404, "Unknown certificate type")
    t = svc.template(ctx.db, ctx.campus_id, doc_type)
    title, body = svc.DEFAULT_TEMPLATES[doc_type]
    diff = apply_changes(t, {"title": title, "body": body})
    if diff:
        audit_ctx(ctx, "update", "document_template", t.id, f"{DOC_TITLES[doc_type]} template reset", diff)
    ctx.db.commit()
    return _tpl_out(t)


# ---------------------------------------------------------------- certificates
class CertificateIn(BaseModel):
    doc_type: str = Field(pattern="^(slc|character|bonafide|experience)$")
    student_id: int | None = None
    employee_id: int | None = None
    conduct: str = Field(default="good", pattern="^(excellent|very good|good|satisfactory)$")
    purpose: str | None = Field(default=None, max_length=120)
    allow_outstanding: bool = False


@router.post("/certificates/preview")
def preview(body: CertificateIn, ctx: Ctx = Depends(require("documents.view"))):
    """The wording as it would be printed, without issuing anything."""
    if body.doc_type == "experience":
        if not body.employee_id:
            raise HTTPException(422, "Choose an employee")
        if not ctx.has("employees.view"):
            raise HTTPException(403, "Viewing staff records needs permission")
        facts = svc.employee_facts(ctx.db, _employee(ctx, body.employee_id), conduct=body.conduct,
                                   purpose=body.purpose or "")
    else:
        if not body.student_id:
            raise HTTPException(422, "Choose a student")
        facts = svc.student_facts(ctx.db, ctx.get_student(body.student_id, include_deleted=True),
                                  conduct=body.conduct, purpose=body.purpose or "")
    t = svc.template(ctx.db, ctx.campus_id, body.doc_type)
    return {"title": t.title, "body": svc.render(t.body, facts),
            "outstanding": facts.get("_balance") if body.doc_type == "slc" else None}


@router.post("/certificates", status_code=201)
def issue(body: CertificateIn, ctx: Ctx = Depends(require("documents.print"))):
    student = employee = None
    if body.doc_type == "experience":
        if not body.employee_id:
            raise HTTPException(422, "Choose an employee")
        if not ctx.has("employees.view"):
            raise HTTPException(403, "Issuing an experience certificate needs access to staff records")
        employee = _employee(ctx, body.employee_id)
    else:
        if not body.student_id:
            raise HTTPException(422, "Choose a student")
        student = ctx.get_student(body.student_id, include_deleted=True)
    if body.allow_outstanding and not ctx.has("fees.approve"):
        raise HTTPException(403, "Only someone who can approve fees may issue an SLC with dues outstanding")
    doc = svc.issue_certificate(ctx.db, campus_id=ctx.campus_id, doc_type=body.doc_type, student=student,
                                employee=employee, conduct=body.conduct, purpose=body.purpose,
                                allow_outstanding=body.allow_outstanding, user_id=ctx.user.id)
    audit_ctx(ctx, "issue", "document", doc.id, f"{doc.title} {doc.serial_no}",
              {"outstanding": [None, svc.student_facts(ctx.db, student)["_balance"]]}
              if body.allow_outstanding and student else None)
    ctx.db.commit()
    return _doc_out(ctx, doc)


def _doc_out(ctx: Ctx, d: IssuedDocument, names: dict | None = None) -> dict:
    facts = d.data.get("facts", d.data)
    return {"id": d.id, "doc_type": d.doc_type, "title": d.title, "serial_no": d.serial_no,
            "subject_type": d.subject_type, "subject_id": d.subject_id,
            "name": facts.get("student_name") or facts.get("employee_name") or facts.get("name"),
            "detail": facts.get("class_name") or facts.get("designation"), "issued_on": d.issued_on,
            "status": d.status, "print_count": d.print_count, "revoked_reason": d.revoked_reason,
            "verification_code": d.verification_code,
            "issued_by": (names or {}).get(d.issued_by_id) if names is not None else None}


def _visible(ctx: Ctx, stmt):
    """Teachers only see documents of students in their sections."""
    allowed = ctx.allowed_section_ids()
    if allowed is None:
        return stmt
    from app.models import Enrollment
    ids = select(Enrollment.student_id).where(Enrollment.section_id.in_(allowed or {-1}))
    return stmt.where(IssuedDocument.subject_type == "student", IssuedDocument.subject_id.in_(ids))


@router.get("/issued")
def issued(doc_type: str | None = None, status: str | None = None, q: str | None = None,
           subject_type: str | None = None, subject_id: int | None = None, page: int = 1, page_size: int = 50,
           ctx: Ctx = Depends(require("documents.view"))):
    stmt = _visible(ctx, select(IssuedDocument).where(IssuedDocument.campus_id == ctx.campus_id))
    if doc_type:
        stmt = stmt.where(IssuedDocument.doc_type == doc_type)
    if status:
        stmt = stmt.where(IssuedDocument.status == status)
    if subject_type and subject_id:
        stmt = stmt.where(IssuedDocument.subject_type == subject_type, IssuedDocument.subject_id == subject_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        sids = select(Student.id).where(Student.campus_id == ctx.campus_id, or_(
            Student.first_name.ilike(like), Student.last_name.ilike(like), Student.admission_no.ilike(like)))
        eids = select(Employee.id).where(Employee.campus_id == ctx.campus_id, or_(
            Employee.full_name.ilike(like), Employee.employee_no.ilike(like)))
        stmt = stmt.where(or_(IssuedDocument.serial_no.ilike(like),
                              IssuedDocument.verification_code == q.strip().upper(),
                              (IssuedDocument.subject_type == "student") & IssuedDocument.subject_id.in_(sids),
                              (IssuedDocument.subject_type == "employee") & IssuedDocument.subject_id.in_(eids)))
    rows, total = paginate(ctx.db, stmt.order_by(IssuedDocument.id.desc()), page, page_size)
    names = dict(ctx.db.execute(select(User.id, User.full_name).where(
        User.id.in_({d.issued_by_id for d in rows if d.issued_by_id}))).all()) if rows else {}
    return {"items": [_doc_out(ctx, d, names) for d in rows], "total": total}


def _issued(ctx: Ctx, doc_id: int) -> IssuedDocument:
    d = ctx.db.get(IssuedDocument, doc_id)
    if d is None or d.campus_id != ctx.campus_id:
        raise HTTPException(404, "Document not found")
    if d.subject_type == "student":
        ctx.get_student(d.subject_id, include_deleted=True)
    elif ctx.is_teacher_only:
        raise HTTPException(403, "Not allowed")
    return d


@router.get("/issued/{doc_id}/pdf")
def issued_pdf(doc_id: int, request: Request, ctx: Ctx = Depends(require("documents.print"))):
    from app.services.document_pdf import certificate_pdf, id_cards_pdf
    d = _issued(ctx, doc_id)
    d.print_count += 1
    ctx.db.flush()
    if d.print_count > 1:
        audit_ctx(ctx, "print", "document", d.id, f"Reprint #{d.print_count} of {d.title} {d.serial_no}")
    if d.doc_type in ("student_id_card", "employee_id_card"):
        return _pdf(id_cards_pdf(ctx.db, ctx.campus_id, [d], base_url(ctx, request)), f"{d.serial_no}.pdf")
    ctx.db.commit()
    return _pdf(certificate_pdf(ctx.db, d, base_url(ctx, request)), f"{d.serial_no}.pdf")


class RevokeIn(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/issued/{doc_id}/revoke")
def revoke(doc_id: int, body: RevokeIn, ctx: Ctx = Depends(require("documents.approve"))):
    d = _issued(ctx, doc_id)
    svc.revoke(ctx.db, d, body.reason)
    audit_ctx(ctx, "revoke", "document", d.id, f"Revoked {d.title} {d.serial_no}: {body.reason}",
              {"status": ["issued", "revoked"]})
    ctx.db.commit()
    return _doc_out(ctx, d)


# ---------------------------------------------------------------- ID cards
def _ids(raw: str | None) -> list[int]:
    try:
        return [int(x) for x in (raw or "").split(",") if x.strip()]
    except ValueError:
        raise HTTPException(422, "Bad id list") from None


@router.get("/id-cards/students")
def student_cards(request: Request, section_id: int | None = None, student_ids: str | None = None,
                  ctx: Ctx = Depends(require("documents.print"))):
    from app.services.document_pdf import id_cards_pdf
    from app.services.exams import roster
    session = ctx.current_session()
    if section_id:
        ctx.ensure_section_access(section_id)
        students = [st for _, st in roster(ctx.db, section_id, session.id)]
    else:
        ids = _ids(student_ids)
        if not ids:
            raise HTTPException(422, "Choose a section or students")
        if len(ids) > 500:
            raise HTTPException(422, "Print at most 500 cards at a time")
        students = [ctx.get_student(i) for i in ids]
    if not students:
        raise HTTPException(409, "No students on the roll")
    docs = svc.issue_student_cards(ctx.db, ctx.campus_id, students, session, ctx.user.id)
    for d in docs:
        d.print_count += 1
    audit_ctx(ctx, "print", "id_cards", section_id, f"Printed {len(docs)} student ID card(s)")
    ctx.db.commit()
    return _pdf(id_cards_pdf(ctx.db, ctx.campus_id, docs, base_url(ctx, request)), "student-id-cards.pdf")


@router.get("/id-cards/employees")
def employee_cards(request: Request, employee_ids: str | None = None, all_active: bool = False,
                   ctx: Ctx = Depends(require("documents.print"))):
    from app.services.document_pdf import id_cards_pdf
    if not ctx.has("employees.view"):
        raise HTTPException(403, "Printing staff cards needs access to staff records")
    if all_active:
        emps = list(ctx.db.scalars(select(Employee).where(Employee.campus_id == ctx.campus_id, Employee.status == "active",
                                                          Employee.deleted_at.is_(None)).order_by(Employee.employee_no)))
    else:
        ids = _ids(employee_ids)
        if not ids:
            raise HTTPException(422, "Choose employees")
        emps = [_employee(ctx, i) for i in ids]
    if not emps:
        raise HTTPException(409, "No employees to print")
    docs = svc.issue_employee_cards(ctx.db, ctx.campus_id, emps, ctx.current_session(), ctx.user.id)
    for d in docs:
        d.print_count += 1
    audit_ctx(ctx, "print", "id_cards", None, f"Printed {len(docs)} employee ID card(s)")
    ctx.db.commit()
    return _pdf(id_cards_pdf(ctx.db, ctx.campus_id, docs, base_url(ctx, request)), "employee-id-cards.pdf")


# ---------------------------------------------------------------- forms, notices, letters
@router.get("/admission-form")
def admission_form(student_id: int | None = None, ctx: Ctx = Depends(require("documents.print"))):
    from app.services.document_pdf import admission_form_pdf
    st = ctx.get_student(student_id, include_deleted=True) if student_id else None
    return _pdf(admission_form_pdf(ctx.db, ctx.campus_id, st),
                f"admission-form-{st.admission_no if st else 'blank'}.pdf")


@router.get("/ptm-notice")
def ptm_notice(section_id: int, meeting_date: date, time_text: str = Query(min_length=2, max_length=40),
               venue: str = Query(min_length=2, max_length=80),
               message: str = Query(default="Your presence is important to discuss your child's progress.",
                                    max_length=800),
               ctx: Ctx = Depends(require("documents.print"))):
    from app.services.document_pdf import ptm_notice_pdf
    from app.services.exams import roster
    sec: Section = ctx.ensure_section_access(section_id)
    if meeting_date < date.today():
        raise HTTPException(422, "The meeting date has passed")
    rows = [(enr, st, sec) for enr, st in roster(ctx.db, sec.id, ctx.current_session().id)]
    return _pdf(ptm_notice_pdf(ctx.db, ctx.campus_id, rows, meeting_date, time_text, venue, message),
                f"ptm-notice-{sec.id}.pdf")


class LetterIn(BaseModel):
    ref_no: str | None = Field(default=None, max_length=40)
    on: date | None = None
    to: str | None = Field(default=None, max_length=300)
    subject: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=8000)


@router.post("/letter")
def letter(body: LetterIn, ctx: Ctx = Depends(require("documents.print"))):
    """A letter on the official letterhead; with no text it prints a blank letterhead page."""
    from app.services.document_pdf import letter_pdf
    if body.body:
        audit_ctx(ctx, "print", "letter", None, f"Letter: {body.subject or '(no subject)'}")
    ctx.db.commit()
    return _pdf(letter_pdf(ctx.db, ctx.campus_id, ref_no=body.ref_no, on=body.on or date.today(), to=body.to,
                           subject=body.subject, body=body.body), "letter.pdf")


class DocSettingsIn(BaseModel):
    verification_base_url: str | None = Field(default=None, max_length=200,
                                              pattern=r"^(https?://[A-Za-z0-9.-]+(:\d+)?(/[^\s]*)?)?$")


@router.get("/settings")
def get_doc_settings(request: Request, ctx: Ctx = Depends(require("documents.view"))):
    from app.models import SchoolProfile
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    return {"verification_base_url": ((p.extra or {}).get("verification_base_url") if p else None) or "",
            "effective_url": base_url(ctx, request)}


@router.put("/settings")
def put_doc_settings(body: DocSettingsIn, request: Request, ctx: Ctx = Depends(require("settings.edit"))):
    from app.models import SchoolProfile
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    if p is None:
        raise HTTPException(409, "Set up the school profile first")
    before = (p.extra or {}).get("verification_base_url")
    new = (body.verification_base_url or "").rstrip("/") or None
    p.extra = {**(p.extra or {}), "verification_base_url": new}
    audit_ctx(ctx, "update", "document_settings", p.id, "QR verification address",
              {"verification_base_url": [before, new]})
    ctx.db.commit()
    return get_doc_settings(request, ctx)


@router.get("/types")
def doc_types(ctx: Ctx = Depends(require("documents.view"))):
    return [{"code": t, "title": DOC_TITLES[t]} for t in DOC_TYPES]


# ---------------------------------------------------------------- public verification (no sign-in)
@public.get("/verify/{code}")
def verify(code: str, db=Depends(get_db)):
    if not (4 <= len(code) <= 16) or not code.isalnum():
        return {"found": False}
    return svc.verify(db, code)
