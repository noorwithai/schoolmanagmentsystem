"""Users, roles & permissions, audit logs, login activity, calendar, employees (basic)."""
from __future__ import annotations

import secrets
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError

from app.api.deps import Ctx, get_ctx, require
from app.core.permissions import ALL_CAMPUS_ROLES, MODULES
from app.core.security import hash_password, validate_password_strength
from app.models import (
    AuditLog,
    CalendarEvent,
    Employee,
    LoginActivity,
    Permission,
    RefreshToken,
    Role,
    Section,
    Subject,
    TeacherAssignment,
    User,
)
from app.services.common import apply_changes, audit_ctx, next_number, paginate

router = APIRouter(tags=["administration"])


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- roles
@router.get("/permissions")
def list_permissions(ctx: Ctx = Depends(require("roles.view"))):
    return {"modules": {m: list(a) for m, a in MODULES.items()}}


@router.get("/roles")
def list_roles(ctx: Ctx = Depends(require("roles.view"))):
    return [{"id": r.id, "code": r.code, "name": r.name, "description": r.description,
             "is_system": r.is_system, "permissions": sorted(p.code for p in r.permissions)}
            for r in ctx.db.scalars(select(Role).order_by(Role.id))]


class RoleIn(BaseModel):
    code: str = Field(min_length=2, max_length=40, pattern=r"^[a-z_]+$")
    name: str = Field(min_length=2, max_length=80)
    description: str | None = None
    permissions: list[str]


def _perm_objs(ctx: Ctx, codes: list[str]) -> list[Permission]:
    perms = list(ctx.db.scalars(select(Permission).where(Permission.code.in_(codes))))
    if len(perms) != len(set(codes)):
        raise HTTPException(422, "Unknown permission codes")
    # nobody can grant permissions they do not hold themselves
    excess = {p.code for p in perms} - ctx.permissions
    if excess:
        raise HTTPException(403, f"You cannot grant permissions you do not have: {sorted(excess)[:5]}")
    return perms


@router.post("/roles", status_code=201)
def create_role(body: RoleIn, ctx: Ctx = Depends(require("roles.create"))):
    r = Role(code=body.code, name=body.name, description=body.description, is_system=False,
             permissions=_perm_objs(ctx, body.permissions))
    ctx.db.add(r)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Role code already exists") from None
    audit_ctx(ctx, "create", "role", r.id, f"Created role {r.name}")
    ctx.db.commit()
    return {"id": r.id}


@router.put("/roles/{role_id}")
def update_role(role_id: int, body: RoleIn, ctx: Ctx = Depends(require("roles.edit"))):
    r = ctx.db.get(Role, role_id)
    if r is None:
        raise HTTPException(404, "Role not found")
    if r.code == "super_admin":
        raise HTTPException(403, "The super administrator role cannot be modified")
    before = sorted(p.code for p in r.permissions)
    r.name, r.description = body.name, body.description
    r.permissions = _perm_objs(ctx, body.permissions)
    audit_ctx(ctx, "update", "role", r.id, f"Updated role {r.name}",
              {"permissions": [before, sorted(body.permissions)]})
    # permissions are loaded from the database on every request, so this applies immediately
    ctx.db.commit()
    return {"id": r.id}


# ---------------------------------------------------------------- users
class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=60, pattern=r"^[a-zA-Z0-9_.-]+$")
    full_name: str = Field(min_length=2, max_length=150)
    email: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    role_codes: list[str] = Field(min_length=1)
    is_active: bool = True
    campus_id: int | None = None
    password: str | None = Field(default=None, min_length=8, max_length=200)


class UserOut(ORM):
    id: int
    username: str
    full_name: str
    email: str | None
    phone: str | None
    is_active: bool
    campus_id: int | None
    last_login_at: object | None
    roles: list[str] = []


def _user_out(u: User) -> UserOut:
    return UserOut(id=u.id, username=u.username, full_name=u.full_name, email=u.email,
                   phone=u.phone, is_active=u.is_active, campus_id=u.campus_id,
                   last_login_at=u.last_login_at, roles=sorted(u.role_codes))


def _roles_for(ctx: Ctx, codes: list[str]) -> list[Role]:
    roles = list(ctx.db.scalars(select(Role).where(Role.code.in_(codes))))
    if len(roles) != len(set(codes)):
        raise HTTPException(422, "Unknown role")
    granted = {p.code for r in roles for p in r.permissions}
    if not granted <= ctx.permissions:
        raise HTTPException(403, "You cannot assign a role with more permissions than your own")
    return roles


@router.get("/users")
def list_users(q: str | None = None, page: int = 1, page_size: int = 50,
               ctx: Ctx = Depends(require("users.view"))):
    stmt = select(User).where(or_(User.campus_id == ctx.campus_id, User.campus_id.is_(None)))
    if q:
        stmt = stmt.where(or_(User.username.ilike(f"%{q}%"), User.full_name.ilike(f"%{q}%")))
    rows, total = paginate(ctx.db, stmt.order_by(User.id), page, page_size)
    return {"items": [_user_out(u) for u in rows], "total": total}


@router.post("/users", status_code=201)
def create_user(body: UserIn, ctx: Ctx = Depends(require("users.create"))):
    roles = _roles_for(ctx, body.role_codes)
    campus_id = body.campus_id if body.campus_id is not None else ctx.campus_id
    if {r.code for r in roles} & ALL_CAMPUS_ROLES and ctx.user.campus_id is None:
        campus_id = body.campus_id  # may be None = all campuses
    elif ctx.user.campus_id is not None and campus_id != ctx.user.campus_id:
        raise HTTPException(403, "You can only create users for your own campus")
    temp = body.password or secrets.token_urlsafe(9) + "A1"
    err = validate_password_strength(temp)
    if err:
        raise HTTPException(422, err)
    u = User(username=body.username.lower(), full_name=body.full_name, email=body.email,
             phone=body.phone, is_active=body.is_active, campus_id=campus_id,
             password_hash=hash_password(temp), must_change_password=True, roles=roles)
    ctx.db.add(u)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Username or email already exists") from None
    audit_ctx(ctx, "create", "user", u.id, f"Created user {u.username} ({', '.join(body.role_codes)})")
    ctx.db.commit()
    out = _user_out(u).model_dump()
    if not body.password:
        out["temporary_password"] = temp  # shown once to the administrator
    return out


@router.put("/users/{user_id}")
def update_user(user_id: int, body: UserIn, ctx: Ctx = Depends(require("users.edit"))):
    u = ctx.db.get(User, user_id)
    if u is None or (ctx.user.campus_id is not None and u.campus_id != ctx.user.campus_id):
        raise HTTPException(404, "User not found")
    if "super_admin" in u.role_codes and "super_admin" not in ctx.roles:
        raise HTTPException(403, "Only a super administrator can edit this account")
    roles = _roles_for(ctx, body.role_codes)
    before = sorted(u.role_codes)
    diff = apply_changes(u, {"full_name": body.full_name, "email": body.email, "phone": body.phone,
                             "is_active": body.is_active})
    u.roles = roles
    if body.password:
        err = validate_password_strength(body.password)
        if err:
            raise HTTPException(422, err)
        u.password_hash = hash_password(body.password)
        u.must_change_password = True
        diff["password"] = ["***", "reset"]
    if not body.is_active or body.password or before != sorted(body.role_codes):
        u.token_version += 1
        ctx.db.execute(update(RefreshToken).where(RefreshToken.user_id == u.id,
                                                  RefreshToken.revoked_at.is_(None))
                       .values(revoked_at=datetime.now(UTC)))
    diff["roles"] = [before, sorted(body.role_codes)]
    audit_ctx(ctx, "update", "user", u.id, f"Updated user {u.username}", diff)
    ctx.db.commit()
    return _user_out(u)


@router.get("/login-activity")
def login_activity(page: int = 1, page_size: int = 50, ctx: Ctx = Depends(require("audit.view"))):
    rows, total = paginate(ctx.db, select(LoginActivity).order_by(LoginActivity.id.desc()),
                           page, page_size)
    return {"items": [{"at": r.created_at, "username": r.username, "success": r.success,
                       "reason": r.reason, "ip": r.ip_address} for r in rows], "total": total}


@router.get("/audit-logs")
def audit_logs(entity_type: str | None = None, user_id: int | None = None,
               start: date | None = None, end: date | None = None,
               page: int = 1, page_size: int = 50, ctx: Ctx = Depends(require("audit.view"))):
    stmt = select(AuditLog).where(AuditLog.campus_id == ctx.campus_id)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if start:
        stmt = stmt.where(AuditLog.created_at >= start)
    if end:
        stmt = stmt.where(AuditLog.created_at < date.fromordinal(end.toordinal() + 1))
    rows, total = paginate(ctx.db, stmt.order_by(AuditLog.id.desc()), page, page_size)
    users = dict(ctx.db.execute(select(User.id, User.full_name)).all())
    return {"items": [{"id": a.id, "at": a.created_at, "user": users.get(a.user_id),
                       "action": a.action, "entity_type": a.entity_type, "entity_id": a.entity_id,
                       "summary": a.summary, "changes": a.changes, "ip": a.ip_address}
                      for a in rows], "total": total}


# ---------------------------------------------------------------- calendar
class EventIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    title_ur: str | None = Field(default=None, max_length=200)
    event_type: str = Field(pattern=r"^(holiday|national_holiday|islamic|exam|ptm|sports|event|meeting|session|custom)$")
    start_date: date
    end_date: date
    is_holiday: bool = False
    is_tentative: bool = False
    description: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _range(self):
        if self.end_date < self.start_date:
            raise ValueError("End date must be on or after start date")
        return self


class EventOut(EventIn, ORM):
    id: int


@router.get("/calendar", response_model=list[EventOut])
def list_events(start: date, end: date, ctx: Ctx = Depends(require("calendar.view"))):
    return ctx.db.scalars(select(CalendarEvent).where(
        CalendarEvent.campus_id == ctx.campus_id, CalendarEvent.start_date <= end,
        CalendarEvent.end_date >= start).order_by(CalendarEvent.start_date)).all()


@router.post("/calendar", response_model=EventOut, status_code=201)
def create_event(body: EventIn, ctx: Ctx = Depends(require("calendar.create"))):
    ev = CalendarEvent(campus_id=ctx.campus_id, created_by_id=ctx.user.id, **body.model_dump())
    ctx.db.add(ev)
    ctx.db.flush()
    audit_ctx(ctx, "create", "calendar_event", ev.id, f"Event {ev.title} {ev.start_date}")
    ctx.db.commit()
    return ev


@router.put("/calendar/{event_id}", response_model=EventOut)
def update_event(event_id: int, body: EventIn, ctx: Ctx = Depends(require("calendar.edit"))):
    ev = ctx.db.get(CalendarEvent, event_id)
    if ev is None or ev.campus_id != ctx.campus_id:
        raise HTTPException(404, "Event not found")
    diff = apply_changes(ev, body.model_dump())
    audit_ctx(ctx, "update", "calendar_event", ev.id, f"Updated {ev.title}", diff)
    ctx.db.commit()
    return ev


@router.delete("/calendar/{event_id}", status_code=204)
def delete_event(event_id: int, ctx: Ctx = Depends(require("calendar.delete"))):
    ev = ctx.db.get(CalendarEvent, event_id)
    if ev is None or ev.campus_id != ctx.campus_id:
        raise HTTPException(404, "Event not found")
    ctx.db.delete(ev)
    audit_ctx(ctx, "delete", "calendar_event", event_id, f"Deleted {ev.title}")
    ctx.db.commit()


# ---------------------------------------------------------------- employees (core record)
class EmployeeIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    father_name: str | None = Field(default=None, max_length=150)
    cnic: str | None = Field(default=None, pattern=r"^\d{5}-?\d{7}-?\d$")
    gender: str = Field(pattern=r"^(male|female|other)$")
    date_of_birth: date | None = None
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=300)
    designation: str = Field(min_length=2, max_length=80)
    department: str | None = Field(default=None, max_length=80)
    employee_type: str = Field(default="teaching", pattern=r"^(teaching|non_teaching)$")
    qualification: str | None = Field(default=None, max_length=200)
    experience_years: int = Field(default=0, ge=0, le=60)
    joining_date: date
    basic_salary: Decimal = Field(default=Decimal("0"), ge=0, le=10_000_000)
    status: str = Field(default="active", pattern=r"^(active|resigned|terminated)$")
    leaving_date: date | None = None


class EmployeeOut(EmployeeIn, ORM):
    id: int
    employee_no: str
    user_id: int | None


@router.get("/employees")
def list_employees(q: str | None = None, employee_type: str | None = None, status: str = "active",
                   page: int = 1, page_size: int = 50, ctx: Ctx = Depends(require("employees.view"))):
    stmt = select(Employee).where(Employee.campus_id == ctx.campus_id, Employee.deleted_at.is_(None))
    if status != "all":
        stmt = stmt.where(Employee.status == status)
    if employee_type:
        stmt = stmt.where(Employee.employee_type == employee_type)
    if q:
        stmt = stmt.where(or_(Employee.full_name.ilike(f"%{q}%"), Employee.employee_no.ilike(f"%{q}%"),
                              Employee.designation.ilike(f"%{q}%")))
    rows, total = paginate(ctx.db, stmt.order_by(Employee.full_name), page, page_size)
    can_salary = ctx.has("payroll.view")
    items = []
    for e in rows:
        d = EmployeeOut.model_validate(e).model_dump()
        if not can_salary:
            d["basic_salary"] = None
        items.append(d)
    return {"items": items, "total": total}


@router.post("/employees", status_code=201)
def create_employee(body: EmployeeIn, ctx: Ctx = Depends(require("employees.create"))):
    if body.basic_salary and not ctx.has("payroll.edit"):
        raise HTTPException(403, "Setting salary requires payroll permission")
    n = next_number(ctx.db, ctx.campus_id, "employee")
    e = Employee(campus_id=ctx.campus_id, employee_no=f"EMP-{n:04d}", **body.model_dump())
    ctx.db.add(e)
    ctx.db.flush()
    audit_ctx(ctx, "create", "employee", e.id, f"Registered employee {e.full_name}")
    ctx.db.commit()
    return EmployeeOut.model_validate(e)


@router.put("/employees/{employee_id}")
def update_employee(employee_id: int, body: EmployeeIn, ctx: Ctx = Depends(require("employees.edit"))):
    e = ctx.db.get(Employee, employee_id)
    if e is None or e.campus_id != ctx.campus_id or e.deleted_at:
        raise HTTPException(404, "Employee not found")
    data = body.model_dump()
    if not ctx.has("payroll.edit"):
        data.pop("basic_salary")
    diff = apply_changes(e, data)
    if "basic_salary" in diff:
        diff["basic_salary"] = ["changed", "changed"]  # do not store salary values in audit text
    audit_ctx(ctx, "update", "employee", e.id, f"Updated employee {e.full_name}", diff)
    ctx.db.commit()
    return EmployeeOut.model_validate(e)


class AssignmentIn(BaseModel):
    employee_id: int
    section_id: int
    subject_id: int | None = None


@router.get("/teacher-assignments")
def list_assignments(employee_id: int | None = None, section_id: int | None = None,
                     ctx: Ctx = Depends(require("classes.view"))):
    sess = ctx.current_session()
    stmt = select(TeacherAssignment).where(TeacherAssignment.session_id == sess.id)
    if employee_id:
        stmt = stmt.where(TeacherAssignment.employee_id == employee_id)
    if section_id:
        stmt = stmt.where(TeacherAssignment.section_id == section_id)
    out = []
    for a in ctx.db.scalars(stmt):
        sec = ctx.db.get(Section, a.section_id)
        if sec.campus_id != ctx.campus_id:
            continue
        sub = ctx.db.get(Subject, a.subject_id) if a.subject_id else None
        emp = ctx.db.get(Employee, a.employee_id)
        out.append({"id": a.id, "employee_id": a.employee_id, "employee_name": emp.full_name,
                    "section_id": a.section_id, "section": sec.label,
                    "subject_id": a.subject_id, "subject": sub.name if sub else None})
    return out


@router.post("/teacher-assignments", status_code=201)
def create_assignment(body: AssignmentIn, ctx: Ctx = Depends(require("classes.edit"))):
    sess = ctx.current_session()
    emp = ctx.db.get(Employee, body.employee_id)
    sec = ctx.db.get(Section, body.section_id)
    if emp is None or emp.campus_id != ctx.campus_id or sec is None or sec.campus_id != ctx.campus_id:
        raise HTTPException(404, "Teacher or section not found")
    if body.subject_id:
        sub = ctx.db.get(Subject, body.subject_id)
        if sub is None or sub.campus_id != ctx.campus_id:
            raise HTTPException(404, "Subject not found")
    a = TeacherAssignment(session_id=sess.id, **body.model_dump())
    ctx.db.add(a)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "This assignment already exists") from None
    audit_ctx(ctx, "create", "teacher_assignment", a.id, f"Assigned {emp.full_name} to {sec.label}")
    ctx.db.commit()
    return {"id": a.id}


@router.delete("/teacher-assignments/{assignment_id}", status_code=204)
def delete_assignment(assignment_id: int, ctx: Ctx = Depends(require("classes.edit"))):
    a = ctx.db.get(TeacherAssignment, assignment_id)
    if a is None or ctx.db.get(Section, a.section_id).campus_id != ctx.campus_id:
        raise HTTPException(404, "Assignment not found")
    ctx.db.delete(a)
    audit_ctx(ctx, "delete", "teacher_assignment", assignment_id, "Removed teacher assignment")
    ctx.db.commit()


@router.get("/notifications")
def notifications(ctx: Ctx = Depends(get_ctx)):
    """Actionable alerts computed live from the database for the current user."""
    from datetime import timedelta

    from sqlalchemy import func

    from app.models import (
        AttendanceCorrection,
        FeeInvoice,
        OutboxMessage,
        StudentAttendance,
    )
    db, out = ctx.db, []
    today = date.today()
    if ctx.user.must_change_password:
        out.append({"id": "pw", "title": "Change your password",
                    "body": "Your password was set by an administrator.", "link": "/account",
                    "level": "warning"})
    if ctx.has("attendance.approve"):
        n = db.scalar(select(func.count()).select_from(AttendanceCorrection).where(
            AttendanceCorrection.campus_id == ctx.campus_id, AttendanceCorrection.status == "pending"))
        if n:
            out.append({"id": "corr", "title": f"{n} attendance correction(s) awaiting approval",
                        "body": "Review requested changes to past attendance.",
                        "link": "/attendance?tab=corrections", "level": "warning"})
    if ctx.has("attendance.create") and today.weekday() < 6:
        holiday = db.scalar(select(CalendarEvent.id).where(
            CalendarEvent.campus_id == ctx.campus_id, CalendarEvent.is_holiday.is_(True),
            CalendarEvent.start_date <= today, CalendarEvent.end_date >= today))
        if not holiday:
            allowed = ctx.allowed_section_ids()
            stmt = select(Section.id).where(Section.campus_id == ctx.campus_id, Section.is_active.is_(True))
            secs = {s for s in db.scalars(stmt) if allowed is None or s in allowed}
            marked = set(db.scalars(select(StudentAttendance.section_id).where(
                StudentAttendance.campus_id == ctx.campus_id, StudentAttendance.date == today).distinct()))
            pending = len(secs - marked)
            if pending:
                out.append({"id": "att", "title": f"Attendance not marked for {pending} section(s)",
                            "body": "Today's attendance is still pending.", "link": "/attendance",
                            "level": "info"})
    if ctx.has("fees.view"):
        n = db.scalar(select(func.count()).select_from(FeeInvoice).where(
            FeeInvoice.campus_id == ctx.campus_id, FeeInvoice.status.in_(("unpaid", "partial")),
            FeeInvoice.due_date < today))
        if n:
            out.append({"id": "fees", "title": f"{n} overdue fee voucher(s)",
                        "body": "See the defaulter list.", "link": "/fees/defaulters", "level": "danger"})
    if ctx.has("communication.view"):
        n = db.scalar(select(func.count()).select_from(OutboxMessage).where(
            OutboxMessage.campus_id == ctx.campus_id, OutboxMessage.status == "queued"))
        if n:
            out.append({"id": "outbox", "title": f"{n} message(s) queued",
                        "body": "Will be sent once a messaging provider is configured/online.",
                        "link": "/settings", "level": "info"})
    if ctx.has("calendar.view"):
        for ev in db.scalars(select(CalendarEvent).where(
                CalendarEvent.campus_id == ctx.campus_id, CalendarEvent.start_date >= today,
                CalendarEvent.start_date <= today + timedelta(days=3)).limit(3)):
            out.append({"id": f"ev{ev.id}", "title": ev.title,
                        "body": f"Starts {ev.start_date.strftime('%d %b')}", "link": "/calendar",
                        "level": "info"})
    return out


@router.get("/search")
def global_search(q: str = Query(min_length=2, max_length=60), ctx: Ctx = Depends(get_ctx)):
    """Global search across students, staff and fee vouchers the user may see."""
    from app.api.v1.students import list_students
    from app.models import FeeInvoice, Student
    results: list[dict] = []
    if ctx.has("students.view"):
        for s in list_students(q=q, class_id=None, section_id=None, status="all", gender=None,
                               sort="name", page=1, page_size=8, ctx=ctx)["items"]:
            results.append({"type": "student", "id": s.id, "title": s.full_name,
                            "subtitle": f"{s.admission_no} · {s.class_name or ''} {s.section_name or ''}".strip(),
                            "link": f"/students/{s.id}"})
    if ctx.has("employees.view"):
        for e in ctx.db.scalars(select(Employee).where(
                Employee.campus_id == ctx.campus_id, Employee.deleted_at.is_(None),
                or_(Employee.full_name.ilike(f"%{q}%"), Employee.employee_no.ilike(f"%{q}%"))).limit(5)):
            results.append({"type": "employee", "id": e.id, "title": e.full_name,
                            "subtitle": f"{e.employee_no} · {e.designation}", "link": "/staff"})
    if ctx.has("fees.view"):
        for inv in ctx.db.scalars(select(FeeInvoice).where(
                FeeInvoice.campus_id == ctx.campus_id, FeeInvoice.invoice_no.ilike(f"%{q}%")).limit(5)):
            st = ctx.db.get(Student, inv.student_id)
            results.append({"type": "voucher", "id": inv.id, "title": inv.invoice_no,
                            "subtitle": f"{st.full_name} · {inv.period} · {inv.status}",
                            "link": f"/fees/students/{inv.student_id}"})
    return results
