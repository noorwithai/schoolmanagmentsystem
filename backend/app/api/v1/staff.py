"""Staff management: profile, photo, employment documents, leave (types, applications,
approval), performance evaluations, resignation / termination records."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import Ctx, get_ctx, require
from app.core.config import get_settings
from app.models import Employee, SchoolProfile, Section, Subject, TeacherAssignment, User
from app.models.staff import (
    SEPARATION_KINDS,
    EmployeeDocument,
    EmployeeSeparation,
    LeaveApplication,
    LeaveType,
    StaffEvaluation,
)
from app.services import staff as svc
from app.services.common import apply_changes, audit_ctx, paginate
from app.services.files import detect_mime, save_upload

router = APIRouter(tags=["staff"])


def _emp(ctx: Ctx, employee_id: int) -> Employee:
    e = ctx.db.get(Employee, employee_id)
    if e is None or e.campus_id != ctx.campus_id or e.deleted_at:
        raise HTTPException(404, "Employee not found")
    return e


def _user_name(ctx: Ctx, user_id: int | None) -> str | None:
    if not user_id:
        return None
    u = ctx.db.get(User, user_id)
    return u.full_name if u else None


# ---------------------------------------------------------------- profile
@router.get("/employees/{employee_id}/profile")
def profile(employee_id: int, ctx: Ctx = Depends(require("employees.view"))):
    e = _emp(ctx, employee_id)
    today = date.today()
    sess = ctx.current_session()
    assigns = []
    for a in ctx.db.scalars(select(TeacherAssignment).where(TeacherAssignment.employee_id == e.id,
                                                            TeacherAssignment.session_id == sess.id)):
        sec = ctx.db.get(Section, a.section_id)
        sub = ctx.db.get(Subject, a.subject_id) if a.subject_id else None
        assigns.append({"id": a.id, "section_id": a.section_id, "section": sec.label,
                        "subject": sub.name if sub else "All subjects"})
    class_of = [s.label for s in ctx.db.scalars(select(Section).where(Section.class_teacher_id == e.id))]
    login = ctx.db.get(User, e.user_id) if e.user_id else None
    return {
        "id": e.id, "employee_no": e.employee_no, "full_name": e.full_name, "father_name": e.father_name,
        "cnic": e.cnic, "gender": e.gender, "date_of_birth": e.date_of_birth, "phone": e.phone, "email": e.email,
        "address": e.address, "designation": e.designation, "department": e.department,
        "employee_type": e.employee_type, "qualification": e.qualification,
        "experience_years": e.experience_years, "joining_date": e.joining_date,
        "basic_salary": e.basic_salary if ctx.has("payroll.view") else None,
        "status": e.status, "leaving_date": e.leaving_date, "has_photo": bool(e.photo_path),
        "login": {"username": login.username, "is_active": login.is_active} if login else None,
        "assignments": assigns, "class_teacher_of": class_of,
        "attendance": svc.attendance_summary(ctx.db, e.id, sess.start_date, min(today, sess.end_date)),
        "leave_balances": svc.balances(ctx.db, ctx.campus_id, e, today),
        "service_years": round((min(today, e.leaving_date or today) - e.joining_date).days / 365.25, 1),
    }


@router.post("/employees/{employee_id}/photo", status_code=204)
def upload_photo(employee_id: int, file: UploadFile = File(...), ctx: Ctx = Depends(require("employees.edit"))):
    e = _emp(ctx, employee_id)
    e.photo_path = save_upload(file, f"employees/{ctx.campus_id}/photos", allowed={"image/png", "image/jpeg"})
    audit_ctx(ctx, "upload", "employee", e.id, f"Updated photo of {e.full_name}")
    ctx.db.commit()


@router.get("/employees/{employee_id}/photo")
def get_photo(employee_id: int, ctx: Ctx = Depends(require("employees.view"))):
    e = _emp(ctx, employee_id)
    if not e.photo_path:
        raise HTTPException(404, "No photo")
    path = get_settings().upload_dir / e.photo_path
    if not path.is_file():
        raise HTTPException(404, "Photo file missing")
    return FileResponse(path, media_type=detect_mime(path))


class LoginLinkIn(BaseModel):
    user_id: int | None = None


@router.put("/employees/{employee_id}/login")
def link_login(employee_id: int, body: LoginLinkIn, ctx: Ctx = Depends(require("employees.edit", "users.edit"))):
    """Link (or unlink) the login a staff member uses, so their own leave, timetable and teaching
    scope follow them."""
    e = _emp(ctx, employee_id)
    if body.user_id is None:
        old = e.user_id
        e.user_id = None
        audit_ctx(ctx, "update", "employee", e.id, f"Unlinked login from {e.full_name}", {"user_id": [old, None]})
        ctx.db.commit()
        return {"login": None}
    u = ctx.db.get(User, body.user_id)
    if u is None or (u.campus_id is not None and u.campus_id != ctx.campus_id):
        raise HTTPException(404, "Login not found")
    if not {r.code for r in u.roles} - {"parent", "student"}:
        raise HTTPException(422, "Parent and student logins cannot be linked to staff")
    other = ctx.db.scalar(select(Employee).where(Employee.user_id == u.id, Employee.id != e.id))
    if other:
        raise HTTPException(409, f"{u.username} is already linked to {other.full_name}")
    old = e.user_id
    e.user_id = u.id
    audit_ctx(ctx, "update", "employee", e.id, f"Linked login {u.username} to {e.full_name}",
              {"user_id": [old, u.id]})
    ctx.db.commit()
    return {"login": {"username": u.username, "is_active": u.is_active}}


# ---------------------------------------------------------------- documents
DOC_TYPES = ("cnic", "degree", "experience_letter", "contract", "appointment_letter", "medical", "other")


@router.get("/employees/{employee_id}/documents")
def list_documents(employee_id: int, ctx: Ctx = Depends(require("employees.view"))):
    e = _emp(ctx, employee_id)
    return [{"id": d.id, "doc_type": d.doc_type, "title": d.title, "original_name": d.original_name,
             "mime_type": d.mime_type, "size_bytes": d.size_bytes, "uploaded_at": d.created_at,
             "uploaded_by": _user_name(ctx, d.uploaded_by_id)}
            for d in ctx.db.scalars(select(EmployeeDocument).where(EmployeeDocument.employee_id == e.id)
                                    .order_by(EmployeeDocument.id.desc()))]


@router.post("/employees/{employee_id}/documents", status_code=201)
def upload_document(employee_id: int, doc_type: str = Form(...), title: str | None = Form(None, max_length=150),
                    file: UploadFile = File(...), ctx: Ctx = Depends(require("employees.edit"))):
    e = _emp(ctx, employee_id)
    if doc_type not in DOC_TYPES:
        raise HTTPException(422, "Unknown document type")
    rel = save_upload(file, f"employees/{ctx.campus_id}/docs")
    path = get_settings().upload_dir / rel
    name = re.sub(r"[^\w.\- ]", "_", file.filename or "document")[:200]
    d = EmployeeDocument(employee_id=e.id, doc_type=doc_type, title=(title or "").strip() or None, file_path=rel,
                         original_name=name, mime_type=detect_mime(path), size_bytes=path.stat().st_size,
                         uploaded_by_id=ctx.user.id)
    ctx.db.add(d)
    ctx.db.flush()
    audit_ctx(ctx, "upload", "employee_document", e.id, f"Uploaded {doc_type} for {e.full_name}: {name}")
    ctx.db.commit()
    return {"id": d.id}


def _doc(ctx: Ctx, employee_id: int, doc_id: int) -> EmployeeDocument:
    e = _emp(ctx, employee_id)
    d = ctx.db.get(EmployeeDocument, doc_id)
    if d is None or d.employee_id != e.id:
        raise HTTPException(404, "Document not found")
    return d


@router.get("/employees/{employee_id}/documents/{doc_id}")
def download_document(employee_id: int, doc_id: int, ctx: Ctx = Depends(require("employees.view"))):
    d = _doc(ctx, employee_id, doc_id)
    path = get_settings().upload_dir / d.file_path
    if not path.is_file():
        raise HTTPException(404, "File missing from storage")
    return FileResponse(path, media_type=d.mime_type, filename=d.original_name)


@router.delete("/employees/{employee_id}/documents/{doc_id}", status_code=204)
def delete_document(employee_id: int, doc_id: int, ctx: Ctx = Depends(require("employees.edit"))):
    d = _doc(ctx, employee_id, doc_id)
    ctx.db.delete(d)
    audit_ctx(ctx, "delete", "employee_document", employee_id, f"Removed document {d.original_name}")
    ctx.db.commit()


# ---------------------------------------------------------------- leave types
class LeaveTypeIn(BaseModel):
    code: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=2, max_length=60)
    name_ur: str | None = Field(default=None, max_length=60)
    days_per_year: int = Field(default=0, ge=0, le=366)
    is_paid: bool = True
    is_active: bool = True


def _lt_out(t: LeaveType) -> dict:
    return {"id": t.id, "code": t.code, "name": t.name, "name_ur": t.name_ur, "days_per_year": t.days_per_year,
            "is_paid": t.is_paid, "is_active": t.is_active}


@router.get("/leave-types")
def list_leave_types(ctx: Ctx = Depends(get_ctx)):
    return [_lt_out(t) for t in ctx.db.scalars(select(LeaveType).where(LeaveType.campus_id == ctx.campus_id)
                                               .order_by(LeaveType.id))]


@router.post("/leave-types", status_code=201)
def create_leave_type(body: LeaveTypeIn, ctx: Ctx = Depends(require("employees.approve"))):
    t = LeaveType(campus_id=ctx.campus_id, **{**body.model_dump(), "code": body.code.upper()})
    ctx.db.add(t)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, f"Leave code {body.code.upper()} already exists") from None
    audit_ctx(ctx, "create", "leave_type", t.id, f"Added leave type {t.name}")
    ctx.db.commit()
    return _lt_out(t)


@router.put("/leave-types/{type_id}")
def update_leave_type(type_id: int, body: LeaveTypeIn, ctx: Ctx = Depends(require("employees.approve"))):
    t = ctx.db.get(LeaveType, type_id)
    if t is None or t.campus_id != ctx.campus_id:
        raise HTTPException(404, "Leave type not found")
    data = body.model_dump()
    data["code"] = data["code"].upper()
    if data["is_paid"] != t.is_paid and ctx.db.scalar(select(LeaveApplication.id).where(
            LeaveApplication.leave_type_id == t.id, LeaveApplication.status == "approved").limit(1)):
        raise HTTPException(409, "Approved leave of this type exists; paid/unpaid cannot change now. "
                                 "Add a new leave type instead.")
    diff = apply_changes(t, data)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, f"Leave code {data['code']} already exists") from None
    audit_ctx(ctx, "update", "leave_type", t.id, f"Updated leave type {t.name}", diff)
    ctx.db.commit()
    return _lt_out(t)


# ---------------------------------------------------------------- leave applications
class LeaveIn(BaseModel):
    employee_id: int | None = None  # omitted = yourself
    leave_type_id: int
    start_date: date
    end_date: date
    reason: str = Field(min_length=3, max_length=500)


class ReviewIn(BaseModel):
    note: str | None = Field(default=None, max_length=300)


class RejectIn(BaseModel):
    note: str = Field(min_length=3, max_length=300)


def _leave_out(ctx: Ctx, a: LeaveApplication, emps: dict | None = None, types: dict | None = None) -> dict:
    e = (emps or {}).get(a.employee_id) or ctx.db.get(Employee, a.employee_id)
    t = (types or {}).get(a.leave_type_id) or ctx.db.get(LeaveType, a.leave_type_id)
    return {"id": a.id, "leave_no": a.leave_no, "employee_id": a.employee_id, "employee_name": e.full_name,
            "employee_no": e.employee_no, "designation": e.designation, "leave_type_id": t.id,
            "leave_type": t.name, "is_paid": t.is_paid, "start_date": a.start_date, "end_date": a.end_date,
            "days": a.days, "reason": a.reason, "status": a.status, "applied_at": a.created_at,
            "applied_by": _user_name(ctx, a.applied_by_id), "reviewed_by": _user_name(ctx, a.reviewed_by_id),
            "reviewed_at": a.reviewed_at, "review_note": a.review_note, "is_mine": e.user_id == ctx.user.id}


@router.get("/leave")
def list_leave(status: str | None = None, employee_id: int | None = None, q: str | None = None,
               date_from: date | None = None, date_to: date | None = None, page: int = 1, page_size: int = 50,
               ctx: Ctx = Depends(require("employees.view"))):
    stmt = select(LeaveApplication).join(Employee, Employee.id == LeaveApplication.employee_id).where(
        LeaveApplication.campus_id == ctx.campus_id)
    if status:
        stmt = stmt.where(LeaveApplication.status == status)
    if employee_id:
        stmt = stmt.where(LeaveApplication.employee_id == employee_id)
    if q:
        stmt = stmt.where(or_(Employee.full_name.ilike(f"%{q}%"), LeaveApplication.leave_no.ilike(f"%{q}%")))
    if date_from:
        stmt = stmt.where(LeaveApplication.end_date >= date_from)
    if date_to:
        stmt = stmt.where(LeaveApplication.start_date <= date_to)
    rows, total = paginate(ctx.db, stmt.order_by(LeaveApplication.start_date.desc(), LeaveApplication.id.desc()),
                           page, page_size)
    types = {t.id: t for t in ctx.db.scalars(select(LeaveType).where(LeaveType.campus_id == ctx.campus_id))}
    pending = ctx.db.scalar(select(func.count()).select_from(LeaveApplication).where(
        LeaveApplication.campus_id == ctx.campus_id, LeaveApplication.status == "pending")) or 0
    return {"items": [_leave_out(ctx, a, types=types) for a in rows], "total": total, "pending": pending}


@router.get("/leave/mine")
def my_leave(ctx: Ctx = Depends(get_ctx)):
    emp = svc.employee_for_user(ctx.db, ctx.user.id)
    if emp is None or emp.campus_id != ctx.campus_id:
        return {"employee": None, "balances": [], "items": []}
    rows = ctx.db.scalars(select(LeaveApplication).where(LeaveApplication.employee_id == emp.id)
                          .order_by(LeaveApplication.start_date.desc()).limit(100))
    return {"employee": {"id": emp.id, "full_name": emp.full_name, "employee_no": emp.employee_no},
            "balances": svc.balances(ctx.db, ctx.campus_id, emp, date.today()),
            "items": [_leave_out(ctx, a) for a in rows]}


@router.get("/employees/{employee_id}/leave")
def employee_leave(employee_id: int, ctx: Ctx = Depends(require("employees.view"))):
    e = _emp(ctx, employee_id)
    rows = ctx.db.scalars(select(LeaveApplication).where(LeaveApplication.employee_id == e.id)
                          .order_by(LeaveApplication.start_date.desc()))
    return {"balances": svc.balances(ctx.db, ctx.campus_id, e, date.today()),
            "items": [_leave_out(ctx, a) for a in rows]}


@router.get("/leave/working-days")
def count_days(start_date: date, end_date: date, ctx: Ctx = Depends(get_ctx)):
    if end_date < start_date or (end_date - start_date).days > 366:
        return {"days": 0}
    return {"days": len(svc.school_days(ctx.db, ctx.campus_id, start_date, end_date))}


@router.post("/leave", status_code=201)
def apply_leave(body: LeaveIn, ctx: Ctx = Depends(get_ctx)):
    mine = svc.employee_for_user(ctx.db, ctx.user.id)
    if body.employee_id is None or (mine and body.employee_id == mine.id):
        if mine is None or mine.campus_id != ctx.campus_id:
            raise HTTPException(403, "Your login is not linked to an employee record")
        emp = mine
    else:
        if not ctx.has("employees.edit"):
            raise HTTPException(403, "You can only apply for your own leave")
        emp = _emp(ctx, body.employee_id)
    t = ctx.db.get(LeaveType, body.leave_type_id)
    if t is None or t.campus_id != ctx.campus_id:
        raise HTTPException(404, "Leave type not found")
    a = svc.apply_leave(ctx.db, ctx.campus_id, emp, t, body.start_date, body.end_date, body.reason.strip(),
                        ctx.user.id)
    audit_ctx(ctx, "create", "leave", a.id, f"{a.leave_no}: {t.name} for {emp.full_name}, {a.days} day(s)")
    ctx.db.commit()
    return _leave_out(ctx, a)


@router.post("/leave/{app_id}/approve")
def approve(app_id: int, body: ReviewIn, ctx: Ctx = Depends(require("employees.approve"))):
    a = svc.approve_leave(ctx.db, ctx.campus_id, app_id, ctx.user, body.note)
    audit_ctx(ctx, "approve", "leave", a.id, f"Approved {a.leave_no} ({a.days} day(s)); attendance updated")
    ctx.db.commit()
    return _leave_out(ctx, a)


@router.post("/leave/{app_id}/reject")
def reject(app_id: int, body: RejectIn, ctx: Ctx = Depends(require("employees.approve"))):
    a = svc.reject_leave(ctx.db, ctx.campus_id, app_id, ctx.user, body.note.strip())
    audit_ctx(ctx, "reject", "leave", a.id, f"Rejected {a.leave_no}: {body.note.strip()}")
    ctx.db.commit()
    return _leave_out(ctx, a)


@router.post("/leave/{app_id}/cancel")
def cancel(app_id: int, body: ReviewIn, ctx: Ctx = Depends(get_ctx)):
    a = ctx.db.get(LeaveApplication, app_id)
    if a is None or a.campus_id != ctx.campus_id:
        raise HTTPException(404, "Leave application not found")
    own = ctx.db.get(Employee, a.employee_id).user_id == ctx.user.id
    if not ctx.has("employees.approve") and not (own and a.status == "pending"):
        raise HTTPException(403, "You can withdraw only your own pending requests")
    was = a.status
    a = svc.cancel_leave(ctx.db, ctx.campus_id, app_id, ctx.user, body.note)
    audit_ctx(ctx, "cancel", "leave", a.id, f"Cancelled {a.leave_no} (was {was})"
              + ("; attendance restored" if was == "approved" else ""))
    ctx.db.commit()
    return _leave_out(ctx, a)


# ---------------------------------------------------------------- evaluations
class CriterionIn(BaseModel):
    key: str = Field(default="", max_length=30)
    label: str = Field(min_length=2, max_length=80)
    max: int = Field(ge=1, le=100)


class EvaluationIn(BaseModel):
    eval_date: date
    period_label: str = Field(min_length=2, max_length=40)
    scores: dict[str, Decimal]
    strengths: str | None = Field(default=None, max_length=2000)
    improvements: str | None = Field(default=None, max_length=2000)
    remarks: str | None = Field(default=None, max_length=2000)


@router.get("/evaluation-criteria")
def get_criteria(ctx: Ctx = Depends(require("employees.view"))):
    return svc.evaluation_criteria(ctx.db, ctx.campus_id)


@router.put("/evaluation-criteria")
def set_criteria(body: list[CriterionIn], ctx: Ctx = Depends(require("employees.approve"))):
    crit = svc.validate_criteria([{**c.model_dump(), "key": c.key or c.label} for c in body])
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    if p is None:
        raise HTTPException(400, "Set up the school profile first")
    p.extra = {**(p.extra or {}), "evaluation_criteria": crit}
    audit_ctx(ctx, "update", "settings", p.id, "Updated staff evaluation criteria")
    ctx.db.commit()
    return crit


def _eval_out(ctx: Ctx, v: StaffEvaluation) -> dict:
    return {"id": v.id, "employee_id": v.employee_id, "eval_date": v.eval_date, "period_label": v.period_label,
            "scores": v.scores, "percent": v.percent, "strengths": v.strengths, "improvements": v.improvements,
            "remarks": v.remarks, "evaluator": _user_name(ctx, v.evaluator_id)}


@router.get("/employees/{employee_id}/evaluations")
def list_evaluations(employee_id: int, ctx: Ctx = Depends(require("employees.view"))):
    e = _emp(ctx, employee_id)
    return [_eval_out(ctx, v) for v in ctx.db.scalars(select(StaffEvaluation).where(
        StaffEvaluation.employee_id == e.id).order_by(StaffEvaluation.eval_date.desc()))]


@router.post("/employees/{employee_id}/evaluations", status_code=201)
def create_evaluation(employee_id: int, body: EvaluationIn, ctx: Ctx = Depends(require("employees.approve"))):
    e = _emp(ctx, employee_id)
    if e.user_id == ctx.user.id:
        raise HTTPException(403, "You cannot evaluate yourself")
    if body.eval_date > date.today():
        raise HTTPException(422, "The evaluation date cannot be in the future")
    rows, pct = svc.score_evaluation(svc.evaluation_criteria(ctx.db, ctx.campus_id), body.scores)
    v = StaffEvaluation(campus_id=ctx.campus_id, employee_id=e.id, eval_date=body.eval_date,
                        period_label=body.period_label.strip(), scores=rows, percent=pct,
                        strengths=body.strengths, improvements=body.improvements, remarks=body.remarks,
                        evaluator_id=ctx.user.id)
    ctx.db.add(v)
    ctx.db.flush()
    audit_ctx(ctx, "create", "staff_evaluation", v.id, f"Evaluated {e.full_name} ({v.period_label}): {pct}%")
    ctx.db.commit()
    return _eval_out(ctx, v)


@router.delete("/evaluations/{eval_id}", status_code=204)
def delete_evaluation(eval_id: int, ctx: Ctx = Depends(require("employees.approve", "employees.delete"))):
    v = ctx.db.get(StaffEvaluation, eval_id)
    if v is None or v.campus_id != ctx.campus_id:
        raise HTTPException(404, "Evaluation not found")
    ctx.db.delete(v)
    audit_ctx(ctx, "delete", "staff_evaluation", eval_id, f"Deleted evaluation {v.period_label} ({v.percent}%)")
    ctx.db.commit()


# ---------------------------------------------------------------- separation
class SeparationIn(BaseModel):
    kind: str
    notice_date: date
    last_working_day: date
    reason: str = Field(min_length=3, max_length=2000)
    clearance_notes: str | None = Field(default=None, max_length=2000)


class CancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


def _sep_out(ctx: Ctx, s: EmployeeSeparation) -> dict:
    e = ctx.db.get(Employee, s.employee_id)
    return {"id": s.id, "employee_id": e.id, "employee_name": e.full_name, "employee_no": e.employee_no,
            "designation": e.designation, "kind": s.kind, "notice_date": s.notice_date,
            "last_working_day": s.last_working_day, "reason": s.reason, "clearance_notes": s.clearance_notes,
            "recorded_by": _user_name(ctx, s.recorded_by_id), "recorded_at": s.created_at,
            "cancelled_at": s.cancelled_at, "cancel_reason": s.cancel_reason}


@router.get("/separations")
def list_separations(ctx: Ctx = Depends(require("employees.view"))):
    if svc.finalize_separations(ctx.db, ctx.campus_id, date.today()):
        ctx.db.commit()
    return [_sep_out(ctx, s) for s in ctx.db.scalars(select(EmployeeSeparation).where(
        EmployeeSeparation.campus_id == ctx.campus_id).order_by(EmployeeSeparation.last_working_day.desc()))]


@router.get("/employees/{employee_id}/separations")
def employee_separations(employee_id: int, ctx: Ctx = Depends(require("employees.view"))):
    e = _emp(ctx, employee_id)
    return [_sep_out(ctx, s) for s in ctx.db.scalars(select(EmployeeSeparation).where(
        EmployeeSeparation.employee_id == e.id).order_by(EmployeeSeparation.id.desc()))]


@router.post("/employees/{employee_id}/separation", status_code=201)
def record_separation(employee_id: int, body: SeparationIn, ctx: Ctx = Depends(require("employees.approve"))):
    if body.kind not in SEPARATION_KINDS:
        raise HTTPException(422, "Unknown separation type")
    e = _emp(ctx, employee_id)
    if e.user_id == ctx.user.id:
        raise HTTPException(403, "Another authorised person must record your own separation")
    sep, effects = svc.separate(ctx.db, ctx.campus_id, e, kind=body.kind, notice_date=body.notice_date,
                                last_working_day=body.last_working_day, reason=body.reason.strip(),
                                clearance_notes=body.clearance_notes, user_id=ctx.user.id, today=date.today())
    ctx.db.flush()
    audit_ctx(ctx, "create", "employee_separation", sep.id,
              f"{body.kind.replace('_', ' ').title()} of {e.full_name}, last day {body.last_working_day:%d-%m-%Y}",
              {"effects": effects})
    ctx.db.commit()
    return {**_sep_out(ctx, sep), "effects": effects}


@router.post("/separations/{sep_id}/cancel")
def cancel_separation(sep_id: int, body: CancelIn, ctx: Ctx = Depends(require("employees.approve"))):
    s = ctx.db.get(EmployeeSeparation, sep_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Record not found")
    e = svc.cancel_separation(ctx.db, s, body.reason.strip())
    audit_ctx(ctx, "cancel", "employee_separation", s.id, f"Cancelled separation of {e.full_name}: {body.reason}")
    ctx.db.commit()
    note = None
    if e.user_id and not ctx.db.get(User, e.user_id).is_active:
        note = "The login stays disabled; enable it again under Users if needed."
    return {**_sep_out(ctx, s), "note": note}

