"""Student information system: admissions, profiles, transfers, promotion, withdrawal,
documents, Excel import/export."""
from __future__ import annotations

import io
import re
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import Ctx, require
from app.core.config import get_settings
from app.models import (
    AcademicSession,
    AuditLog,
    Enrollment,
    FeeCategory,
    SchoolClass,
    Section,
    Student,
    StudentDocument,
)
from app.services import students as svc
from app.services.common import apply_changes, audit_ctx, next_number, paginate
from app.services.files import detect_mime, save_upload

router = APIRouter(prefix="/students", tags=["students"])

PHONE_RE = r"^[0-9+\-\s]{7,20}$"
CNIC_RE = r"^\d{5}-?\d{7}-?\d$"


class GuardianIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    relation: str = Field(default="Father", max_length=30)
    cnic: str | None = Field(default=None, pattern=CNIC_RE)
    phone: str = Field(pattern=PHONE_RE)
    whatsapp: str | None = Field(default=None, pattern=PHONE_RE)
    email: str | None = Field(default=None, max_length=120)
    occupation: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=300)
    whatsapp_consent: bool = False


class StudentBase(BaseModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str | None = Field(default=None, max_length=80)
    father_name: str = Field(min_length=2, max_length=150)
    mother_name: str | None = Field(default=None, max_length=150)
    b_form_no: str | None = Field(default=None, pattern=CNIC_RE)
    date_of_birth: date
    gender: str = Field(pattern=r"^(male|female|other)$")
    blood_group: str | None = Field(default=None, pattern=r"^(A|B|AB|O)[+-]$")
    religion: str | None = Field(default=None, max_length=30)
    nationality: str = Field(default="Pakistani", max_length=40)
    address: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, max_length=60)
    parent_phone: str | None = Field(default=None, pattern=PHONE_RE)
    parent_whatsapp: str | None = Field(default=None, pattern=PHONE_RE)
    emergency_contact_name: str | None = Field(default=None, max_length=150)
    emergency_contact_phone: str | None = Field(default=None, pattern=PHONE_RE)
    previous_school: str | None = Field(default=None, max_length=200)
    medical_info: str | None = Field(default=None, max_length=2000)
    fee_category_id: int | None = None
    discount_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    scholarship_note: str | None = Field(default=None, max_length=200)

    @field_validator("date_of_birth")
    @classmethod
    def _dob(cls, v: date) -> date:
        if v >= date.today():
            raise ValueError("Date of birth must be in the past")
        if v.year < 1950:
            raise ValueError("Date of birth looks invalid")
        return v

    @field_validator("first_name", "last_name", "father_name", "mother_name")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v


class AdmissionIn(StudentBase):
    section_id: int
    admission_date: date = Field(default_factory=date.today)
    gr_no: str | None = Field(default=None, max_length=30)
    roll_no: int | None = Field(default=None, ge=1, le=999)
    guardian: GuardianIn | None = None


class StudentUpdate(StudentBase):
    gr_no: str = Field(min_length=1, max_length=30)
    admission_date: date


class StudentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    admission_no: str
    gr_no: str
    first_name: str
    last_name: str | None
    full_name: str
    father_name: str
    gender: str
    date_of_birth: date
    parent_phone: str | None
    status: str
    admission_date: date
    has_photo: bool = False
    class_id: int | None = None
    class_name: str | None = None
    section_id: int | None = None
    section_name: str | None = None
    roll_no: int | None = None


def _out(st: Student, session_id: int | None) -> StudentOut:
    o = StudentOut.model_validate(st)
    o.has_photo = bool(st.photo_path)
    e = svc.active_enrollment(st, session_id) or svc.active_enrollment(st)
    if e is None and st.enrollments:
        e = st.enrollments[-1]
    if e is not None:
        o.section_id = e.section_id
        o.section_name = e.section.name
        o.class_id = e.section.class_id
        o.class_name = e.section.school_class.name
        o.roll_no = e.roll_no
    return o


def _current_session_id(ctx: Ctx) -> int | None:
    return ctx.db.scalar(select(AcademicSession.id).where(
        AcademicSession.campus_id == ctx.campus_id, AcademicSession.is_current.is_(True)))


@router.get("")
def list_students(
    q: str | None = None,
    class_id: int | None = None,
    section_id: int | None = None,
    status: str | None = "active",
    gender: str | None = None,
    sort: str = Query("name", pattern=r"^(name|admission_no|roll_no|recent)$"),
    page: int = 1,
    page_size: int = 25,
    ctx: Ctx = Depends(require("students.view")),
):
    sess_id = _current_session_id(ctx)
    stmt = select(Student).where(Student.campus_id == ctx.campus_id, Student.deleted_at.is_(None))
    if status and status != "all":
        stmt = stmt.where(Student.status == status)
    if gender:
        stmt = stmt.where(Student.gender == gender)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Student.first_name.ilike(like), Student.last_name.ilike(like),
                              Student.father_name.ilike(like), Student.admission_no.ilike(like),
                              Student.gr_no.ilike(like), Student.b_form_no.ilike(like),
                              Student.parent_phone.ilike(like)))
    allowed = ctx.allowed_section_ids()
    need_join = class_id or section_id or allowed is not None or sort == "roll_no"
    if need_join:
        stmt = stmt.join(Enrollment, (Enrollment.student_id == Student.id) &
                         (Enrollment.status == "active"))
        if sess_id:
            stmt = stmt.where(Enrollment.session_id == sess_id)
        if section_id:
            stmt = stmt.where(Enrollment.section_id == section_id)
        if class_id:
            stmt = stmt.join(Section, Section.id == Enrollment.section_id).where(
                Section.class_id == class_id)
        if allowed is not None:
            stmt = stmt.where(Enrollment.section_id.in_(allowed or {-1}))
    order = {
        "name": (Student.first_name, Student.last_name),
        "admission_no": (Student.admission_no,),
        "recent": (Student.id.desc(),),
        "roll_no": (Enrollment.roll_no, Student.first_name) if need_join else (Student.first_name,),
    }[sort]
    rows, total = paginate(ctx.db, stmt.order_by(*order), page, page_size)
    return {"items": [_out(s, sess_id) for s in rows], "total": total, "page": page,
            "page_size": page_size}


@router.post("", status_code=201)
def admit_student(body: AdmissionIn, ctx: Ctx = Depends(require("students.create"))):
    db = ctx.db
    session = ctx.current_session()
    section = ctx.ensure_section_access(body.section_id)
    if not section.is_active:
        raise HTTPException(422, "Section is inactive")
    if body.fee_category_id:
        fc = db.get(FeeCategory, body.fee_category_id)
        if fc is None or fc.campus_id != ctx.campus_id:
            raise HTTPException(422, "Fee category not found")
    if body.b_form_no:
        dup = db.scalar(select(Student).where(Student.campus_id == ctx.campus_id,
                                              Student.b_form_no == body.b_form_no,
                                              Student.deleted_at.is_(None)))
        if dup:
            raise HTTPException(409, f"A student with this B-Form already exists ({dup.admission_no})")
    gr_no = body.gr_no.strip() if body.gr_no else svc.generate_gr_no(db, ctx.campus_id)
    if db.scalar(select(Student.id).where(Student.campus_id == ctx.campus_id, Student.gr_no == gr_no)):
        raise HTTPException(409, f"GR number {gr_no} is already in use")

    data = body.model_dump(exclude={"section_id", "gr_no", "roll_no", "guardian"})
    st = Student(campus_id=ctx.campus_id, gr_no=gr_no,
                 admission_no=svc.generate_admission_no(db, ctx.campus_id, body.admission_date),
                 **data)
    db.add(st)
    db.flush()
    svc.place_student(db, st, section, session, body.admission_date, body.roll_no, "New admission")
    if body.guardian:
        gdata = body.guardian.model_dump(exclude={"relation"})
        g = svc.find_or_create_guardian(db, ctx.campus_id, gdata)
        svc.link_guardian(db, st, g, body.guardian.relation, True)
        if not st.parent_phone:
            st.parent_phone = g.phone
        if not st.parent_whatsapp and g.whatsapp:
            st.parent_whatsapp = g.whatsapp
    audit_ctx(ctx, "create", "student", st.id, f"Admitted {st.full_name} ({st.admission_no})")
    db.commit()
    db.refresh(st)
    return _out(st, session.id)


@router.get("/import-template")
def import_template(ctx: Ctx = Depends(require("students.create"))):
    wb = Workbook()
    ws = wb.active
    ws.title = "Students"
    ws.append(IMPORT_COLUMNS)
    ws.append(["Ali", "Raza", "Muhammad Raza", "Ayesha Raza", "2016-04-12", "male", "Class 3",
               "A", "35201-1234567-1", "0300-1234567", "House 1, Street 2", "", "B+"])
    return _xlsx(wb, "student_import_template.xlsx")


IMPORT_COLUMNS = ["first_name", "last_name", "father_name", "mother_name", "date_of_birth",
                  "gender", "class", "section", "father_cnic", "parent_phone", "address",
                  "gr_no", "blood_group"]


@router.post("/import")
def import_students(file: UploadFile = File(...), dry_run: bool = Form(False),
                    ctx: Ctx = Depends(require("students.create"))):
    """Bulk import from Excel. All rows are validated first; nothing is saved if any row fails."""
    db = ctx.db
    session = ctx.current_session()
    try:
        wb = load_workbook(io.BytesIO(file.file.read(5 * 1024 * 1024)), read_only=True, data_only=True)
    except Exception:
        raise HTTPException(422, "Could not read the Excel file (.xlsx expected)") from None
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise HTTPException(422, "The sheet is empty")
    header = [str(h).strip().lower() if h else "" for h in rows[0]]
    missing = [c for c in ("first_name", "father_name", "date_of_birth", "gender", "class", "section")
               if c not in header]
    if missing:
        raise HTTPException(422, f"Missing columns: {', '.join(missing)}")
    sections = {(s.school_class.name.lower(), s.name.lower()): s for s in db.scalars(
        select(Section).where(Section.campus_id == ctx.campus_id, Section.is_active.is_(True)))}
    errors, parsed = [], []
    for i, raw in enumerate(rows[1:], start=2):
        if not any(raw):
            continue
        r = {header[j]: (raw[j] if j < len(raw) else None) for j in range(len(header))}
        try:
            dob = r["date_of_birth"]
            if isinstance(dob, datetime):
                dob = dob.date()
            elif isinstance(dob, str):
                dob = date.fromisoformat(dob.strip())
            key = (str(r["class"]).strip().lower(), str(r["section"]).strip().lower())
            if key not in sections:
                raise ValueError(f"class/section '{r['class']} {r['section']}' not found")
            g = None
            if r.get("parent_phone"):
                g = GuardianIn(full_name=str(r["father_name"]), relation="Father",
                               cnic=(str(r["father_cnic"]).strip() if r.get("father_cnic") else None),
                               phone=str(r["parent_phone"]).strip())
            adm = AdmissionIn(
                first_name=str(r["first_name"]), last_name=(str(r["last_name"]) if r.get("last_name") else None),
                father_name=str(r["father_name"]),
                mother_name=(str(r["mother_name"]) if r.get("mother_name") else None),
                date_of_birth=dob, gender=str(r["gender"]).strip().lower(),
                address=(str(r["address"]) if r.get("address") else None),
                parent_phone=(str(r["parent_phone"]).strip() if r.get("parent_phone") else None),
                blood_group=(str(r["blood_group"]).strip().upper() if r.get("blood_group") else None),
                gr_no=(str(r["gr_no"]).strip() if r.get("gr_no") else None),
                section_id=sections[key].id, guardian=g)
            parsed.append((i, adm, sections[key]))
        except Exception as exc:  # validation errors reported per row
            msg = str(exc).split("\n")[0] if not hasattr(exc, "errors") else "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            errors.append({"row": i, "error": msg})
    if errors or dry_run:
        return {"imported": 0, "valid_rows": len(parsed), "errors": errors}
    for _, adm, section in parsed:
        gr = adm.gr_no or svc.generate_gr_no(db, ctx.campus_id)
        st = Student(campus_id=ctx.campus_id, gr_no=gr,
                     admission_no=svc.generate_admission_no(db, ctx.campus_id, adm.admission_date),
                     **adm.model_dump(exclude={"section_id", "gr_no", "roll_no", "guardian"}))
        db.add(st)
        db.flush()
        svc.place_student(db, st, section, session, adm.admission_date, None, "Excel import")
        if adm.guardian:
            gd = svc.find_or_create_guardian(db, ctx.campus_id,
                                             adm.guardian.model_dump(exclude={"relation"}))
            svc.link_guardian(db, st, gd, "Father", True)
    audit_ctx(ctx, "import", "student", None, f"Imported {len(parsed)} students from Excel")
    db.commit()
    return {"imported": len(parsed), "valid_rows": len(parsed), "errors": []}


def _xlsx(wb: Workbook, filename: str) -> StreamingResponse:
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/export")
def export_students(class_id: int | None = None, section_id: int | None = None,
                    status: str = "active", ctx: Ctx = Depends(require("students.export"))):
    data = list_students(q=None, class_id=class_id, section_id=section_id, status=status,
                         gender=None, sort="roll_no", page=1, page_size=500, ctx=ctx)
    wb = Workbook()
    ws = wb.active
    ws.title = "Students"
    ws.append(["Admission No", "GR No", "Roll", "Name", "Father Name", "Class", "Section",
               "Gender", "Date of Birth", "Parent Phone", "Status", "Admission Date"])
    for s in data["items"]:
        ws.append([s.admission_no, s.gr_no, s.roll_no, s.full_name, s.father_name, s.class_name,
                   s.section_name, s.gender, s.date_of_birth, s.parent_phone, s.status,
                   s.admission_date])
    audit_ctx(ctx, "export", "student", None, f"Exported {len(data['items'])} students")
    ctx.db.commit()
    return _xlsx(wb, "students.xlsx")


@router.get("/{student_id}")
def get_student(student_id: int, ctx: Ctx = Depends(require("students.view"))):
    st = ctx.get_student(student_id)
    sess_id = _current_session_id(ctx)
    base = _out(st, sess_id).model_dump()
    detail = {c: getattr(st, c) for c in StudentBase.model_fields}
    sessions = dict(ctx.db.execute(select(AcademicSession.id, AcademicSession.name)
                                   .where(AcademicSession.campus_id == ctx.campus_id)).all())
    fee_cat = ctx.db.get(FeeCategory, st.fee_category_id) if st.fee_category_id else None
    return {
        **detail, **base,
        "leaving_date": st.leaving_date, "leaving_reason": st.leaving_reason, "slc_no": st.slc_no,
        "fee_category_name": fee_cat.name if fee_cat else None,
        "guardians": [{
            "id": l.guardian.id, "relation": l.relation, "is_primary": l.is_primary,
            "full_name": l.guardian.full_name, "cnic": l.guardian.cnic, "phone": l.guardian.phone,
            "whatsapp": l.guardian.whatsapp, "email": l.guardian.email,
            "occupation": l.guardian.occupation, "has_portal_account": bool(l.guardian.user_id),
        } for l in st.guardian_links],
        "siblings": [{"id": s.id, "full_name": s.full_name, "admission_no": s.admission_no,
                      **{k: v for k, v in _out(s, sess_id).model_dump().items()
                         if k in ("class_name", "section_name", "status")}}
                     for s in svc.siblings(ctx.db, st)],
        "enrollments": [{
            "id": e.id, "session": sessions.get(e.session_id), "class_name": e.section.school_class.name,
            "section_name": e.section.name, "roll_no": e.roll_no, "status": e.status,
            "start_date": e.start_date, "end_date": e.end_date, "remarks": e.remarks,
        } for e in reversed(st.enrollments)],
        "documents": [{"id": d.id, "doc_type": d.doc_type, "original_name": d.original_name,
                       "size_bytes": d.size_bytes, "created_at": d.created_at}
                      for d in ctx.db.scalars(select(StudentDocument).where(
                          StudentDocument.student_id == st.id).order_by(StudentDocument.id))],
    }


@router.put("/{student_id}")
def update_student(student_id: int, body: StudentUpdate,
                   ctx: Ctx = Depends(require("students.edit"))):
    st = ctx.get_student(student_id)
    if body.gr_no != st.gr_no and ctx.db.scalar(select(Student.id).where(
            Student.campus_id == ctx.campus_id, Student.gr_no == body.gr_no)):
        raise HTTPException(409, f"GR number {body.gr_no} is already in use")
    diff = apply_changes(st, body.model_dump())
    audit_ctx(ctx, "update", "student", st.id, f"Updated {st.full_name}", diff)
    ctx.db.commit()
    return get_student(student_id, ctx)


@router.delete("/{student_id}", status_code=204)
def delete_student(student_id: int, ctx: Ctx = Depends(require("students.delete"))):
    """Soft delete (record kept for audit; hidden from lists)."""
    st = ctx.get_student(student_id)
    st.deleted_at = datetime.now(UTC)
    for e in st.enrollments:
        if e.status == "active":
            e.status = "withdrawn"
            e.end_date = date.today()
    audit_ctx(ctx, "delete", "student", st.id, f"Deleted {st.full_name} ({st.admission_no})")
    ctx.db.commit()


# ---------------------------------------------------------------- photo & documents
@router.post("/{student_id}/photo", status_code=204)
def upload_photo(student_id: int, file: UploadFile = File(...),
                 ctx: Ctx = Depends(require("students.edit"))):
    st = ctx.get_student(student_id)
    st.photo_path = save_upload(file, f"students/{ctx.campus_id}/photos",
                                allowed={"image/png", "image/jpeg"})
    audit_ctx(ctx, "upload", "student", st.id, "Updated photo")
    ctx.db.commit()


@router.get("/{student_id}/photo")
def get_photo(student_id: int, ctx: Ctx = Depends(require("students.view"))):
    st = ctx.get_student(student_id)
    if not st.photo_path:
        raise HTTPException(404, "No photo")
    path = get_settings().upload_dir / st.photo_path
    if not path.is_file():
        raise HTTPException(404, "Photo file missing")
    return FileResponse(path, media_type=detect_mime(path))


@router.post("/{student_id}/documents", status_code=201)
def upload_document(student_id: int, doc_type: str = Form(..., max_length=40),
                    file: UploadFile = File(...), ctx: Ctx = Depends(require("students.edit"))):
    st = ctx.get_student(student_id)
    rel = save_upload(file, f"students/{ctx.campus_id}/docs")
    path = get_settings().upload_dir / rel
    name = re.sub(r"[^\w.\- ]", "_", file.filename or "document")[:200]
    d = StudentDocument(student_id=st.id, doc_type=doc_type, file_path=rel, original_name=name,
                        mime_type=detect_mime(path), size_bytes=path.stat().st_size,
                        uploaded_by_id=ctx.user.id)
    ctx.db.add(d)
    audit_ctx(ctx, "upload", "student_document", st.id, f"Uploaded {doc_type}: {name}")
    ctx.db.commit()
    return {"id": d.id}


@router.get("/{student_id}/documents/{doc_id}")
def download_document(student_id: int, doc_id: int, ctx: Ctx = Depends(require("students.view"))):
    st = ctx.get_student(student_id)
    d = ctx.db.get(StudentDocument, doc_id)
    if d is None or d.student_id != st.id:
        raise HTTPException(404, "Document not found")
    return FileResponse(get_settings().upload_dir / d.file_path, media_type=d.mime_type,
                        filename=d.original_name)


@router.delete("/{student_id}/documents/{doc_id}", status_code=204)
def delete_document(student_id: int, doc_id: int, ctx: Ctx = Depends(require("students.edit"))):
    st = ctx.get_student(student_id)
    d = ctx.db.get(StudentDocument, doc_id)
    if d is None or d.student_id != st.id:
        raise HTTPException(404, "Document not found")
    ctx.db.delete(d)
    audit_ctx(ctx, "delete", "student_document", st.id, f"Removed document {d.original_name}")
    ctx.db.commit()


# ---------------------------------------------------------------- movement
class TransferIn(BaseModel):
    section_id: int
    roll_no: int | None = Field(default=None, ge=1, le=999)
    reason: str = Field(default="Section transfer", max_length=200)


@router.post("/{student_id}/transfer")
def transfer_student(student_id: int, body: TransferIn,
                     ctx: Ctx = Depends(require("students.edit"))):
    db = ctx.db
    st = ctx.get_student(student_id)
    if st.status != "active":
        raise HTTPException(409, "Only active students can be transferred")
    session = ctx.current_session()
    target = ctx.ensure_section_access(body.section_id)
    cur = svc.active_enrollment(st, session.id)
    if cur and cur.section_id == target.id:
        raise HTTPException(409, "Student is already in this section")
    if cur:
        cur.status = "transferred"
        cur.end_date = date.today()
        db.flush()
    svc.place_student(db, st, target, session, date.today(), body.roll_no, body.reason)
    audit_ctx(ctx, "transfer", "student", st.id, f"Transferred {st.full_name} to {target.label}",
              {"from_section": cur.section_id if cur else None, "to_section": target.id})
    db.commit()
    return _out(st, session.id)


class PromoteIn(BaseModel):
    student_ids: list[int] = Field(min_length=1)
    to_session_id: int
    to_section_id: int
    keep_roll_numbers: bool = False
    status_for_others: str | None = None


@router.post("/promote")
def promote_students(body: PromoteIn, ctx: Ctx = Depends(require("students.approve"))):
    """Move students into a section of the next session; their old placement is closed
    as 'promoted'. Runs in one transaction: all succeed or none."""
    db = ctx.db
    to_session = db.get(AcademicSession, body.to_session_id)
    if to_session is None or to_session.campus_id != ctx.campus_id:
        raise HTTPException(404, "Target session not found")
    target = ctx.ensure_section_access(body.to_section_id)
    promoted, skipped = [], []
    for sid in body.student_ids:
        st = ctx.get_student(sid)
        if st.status != "active":
            skipped.append({"id": sid, "reason": "not active"})
            continue
        if svc.active_enrollment(st, to_session.id):
            skipped.append({"id": sid, "reason": "already placed in target session"})
            continue
        cur = svc.active_enrollment(st)
        roll = cur.roll_no if (cur and body.keep_roll_numbers) else None
        if roll and svc.roll_taken(db, target.id, to_session.id, roll):
            roll = None
        if cur:
            cur.status = "promoted"
            cur.end_date = to_session.start_date
            db.flush()
        svc.place_student(db, st, target, to_session, to_session.start_date, roll,
                          f"Promoted from {cur.section.label}" if cur else "Promoted")
        promoted.append(sid)
    audit_ctx(ctx, "promote", "student", None,
              f"Promoted {len(promoted)} students to {target.label} ({to_session.name})",
              {"student_ids": promoted})
    db.commit()
    return {"promoted": len(promoted), "skipped": skipped}


class WithdrawIn(BaseModel):
    leaving_date: date = Field(default_factory=date.today)
    reason: str = Field(min_length=2, max_length=300)
    status: str = Field(default="withdrawn", pattern=r"^(withdrawn|transferred_out|graduated|alumni)$")
    issue_slc: bool = True


@router.post("/{student_id}/withdraw")
def withdraw_student(student_id: int, body: WithdrawIn,
                     ctx: Ctx = Depends(require("students.approve"))):
    st = ctx.get_student(student_id)
    if st.status != "active":
        raise HTTPException(409, f"Student is already {st.status}")
    if body.leaving_date < st.admission_date:
        raise HTTPException(422, "Leaving date cannot be before admission date")
    st.status = body.status
    st.leaving_date = body.leaving_date
    st.leaving_reason = body.reason
    if body.issue_slc and not st.slc_no:
        st.slc_no = f"SLC-{body.leaving_date.year}-{next_number(ctx.db, ctx.campus_id, 'slc'):04d}"
    for e in st.enrollments:
        if e.status == "active":
            e.status = "completed" if body.status in ("graduated", "alumni") else "withdrawn"
            e.end_date = body.leaving_date
    audit_ctx(ctx, "withdraw", "student", st.id, f"{st.full_name} marked {body.status}",
              {"reason": body.reason, "slc_no": st.slc_no})
    ctx.db.commit()
    return {"status": st.status, "slc_no": st.slc_no}


@router.get("/{student_id}/history")
def student_history(student_id: int, ctx: Ctx = Depends(require("students.view"))):
    st = ctx.get_student(student_id)
    logs = ctx.db.scalars(select(AuditLog).where(AuditLog.entity_type == "student",
                                                 AuditLog.entity_id == str(st.id))
                          .order_by(AuditLog.id.desc()).limit(200))
    return [{"at": l.created_at, "action": l.action, "summary": l.summary, "changes": l.changes}
            for l in logs]


def class_lookup(db: Session, campus_id: int) -> dict[int, str]:
    return dict(db.execute(select(SchoolClass.id, SchoolClass.name)
                           .where(SchoolClass.campus_id == campus_id)).all())
