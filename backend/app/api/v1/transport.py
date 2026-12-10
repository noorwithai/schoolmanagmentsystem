"""Transport: vehicles, routes and stops, student assignments (feeding the monthly transport fee),
document-expiry alerts, vehicle expenses (posted to accounts), printable rider lists and exports."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator, model_validator
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, Spacer, Table, TableStyle
from sqlalchemy import func, or_, select

from app.api.deps import Ctx, require
from app.models import MoneyAccount, Section, Student
from app.models.transport import (
    EXPENSE_KINDS,
    VEHICLE_OWNERSHIP,
    VEHICLE_TYPES,
    RouteStop,
    TransportAssignment,
    TransportRoute,
    Vehicle,
    VehicleExpense,
)
from app.services import export
from app.services import transport as svc
from app.services.common import apply_changes, audit_ctx, paginate
from app.services.fees import q
from app.services.pdf import NORMAL, SMALL, build, letterhead
from app.services.students import active_enrollment

router = APIRouter(prefix="/transport", tags=["transport"])
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"
GRID = colors.HexColor("#cbd5e1")
HEAD = colors.HexColor("#e2f3f1")


def _s(v) -> str | None:
    return None if v is None else str(v)


def _opt_time(v: str | None) -> str | None:
    if v in (None, ""):
        return None
    if not re.match(TIME, v):
        raise ValueError("Use a 24-hour time such as 07:15")
    return v


# ---------------------------------------------------------------- summary
@router.get("/summary")
def summary(ctx: Ctx = Depends(require("transport.view"))):
    cid = ctx.campus_id
    vehicles = ctx.db.scalars(select(Vehicle).where(Vehicle.campus_id == cid, Vehicle.is_active.is_(True))).all()
    routes = ctx.db.scalar(select(func.count()).select_from(TransportRoute).where(
        TransportRoute.campus_id == cid, TransportRoute.is_active.is_(True))) or 0
    riders, fees = ctx.db.execute(select(func.count(), func.coalesce(func.sum(TransportAssignment.monthly_fee), 0)).where(
        TransportAssignment.campus_id == cid, TransportAssignment.status == "active")).one()
    seats = ctx.db.scalar(select(func.coalesce(func.sum(Vehicle.capacity), 0)).where(
        Vehicle.campus_id == cid, Vehicle.is_active.is_(True), Vehicle.id.in_(
            select(TransportRoute.vehicle_id).where(TransportRoute.is_active.is_(True))))) or 0
    month_start = date.today().replace(day=1)
    spent = ctx.db.scalar(select(func.coalesce(func.sum(VehicleExpense.amount), 0)).where(
        VehicleExpense.campus_id == cid, VehicleExpense.status == "posted",
        VehicleExpense.expense_date >= month_start)) or 0
    return {"vehicles": len(vehicles), "routes": routes, "riders": riders, "seats": seats,
            "monthly_fees": str(q(fees)), "expenses_this_month": str(q(spent)),
            "expiring": svc.expiring_documents(ctx.db, cid, date.today())}


# ---------------------------------------------------------------- vehicles
class VehicleIn(BaseModel):
    reg_no: str = Field(min_length=2, max_length=20)
    vehicle_type: str = "van"
    make_model: str | None = Field(default=None, max_length=80)
    capacity: int = Field(ge=1, le=100)
    ownership: str = "school"
    driver_name: str | None = Field(default=None, max_length=150)
    driver_phone: str | None = Field(default=None, max_length=30)
    driver_cnic: str | None = Field(default=None, pattern=r"^\d{5}-\d{7}-\d$")
    driver_license_no: str | None = Field(default=None, max_length=40)
    driver_license_expiry: date | None = None
    conductor_name: str | None = Field(default=None, max_length=150)
    conductor_phone: str | None = Field(default=None, max_length=30)
    fitness_expiry: date | None = None
    insurance_expiry: date | None = None
    route_permit_expiry: date | None = None
    notes: str | None = Field(default=None, max_length=300)
    is_active: bool = True

    @model_validator(mode="after")
    def _check(self):
        if self.vehicle_type not in VEHICLE_TYPES:
            raise ValueError("Unknown vehicle type")
        if self.ownership not in VEHICLE_OWNERSHIP:
            raise ValueError("Ownership must be school or contract")
        self.reg_no = re.sub(r"\s+", " ", self.reg_no.strip().upper())
        for f in ("driver_name", "driver_phone", "driver_license_no", "conductor_name", "conductor_phone", "make_model", "notes"):
            v = getattr(self, f)
            setattr(self, f, v.strip() or None if isinstance(v, str) else v)
        return self


def _vehicle_out(ctx: Ctx, v: Vehicle) -> dict:
    routes = ctx.db.scalars(select(TransportRoute).where(TransportRoute.vehicle_id == v.id,
                                                         TransportRoute.is_active.is_(True))).all()
    n = sum(svc.riders(ctx.db, r.id) for r in routes)
    d = {c.name: getattr(v, c.name) for c in Vehicle.__table__.columns if c.name not in ("created_at", "updated_at", "campus_id")}
    return {**d, "routes": [r.name for r in routes], "riders": n,
            "documents": [x for x in svc.expiring_documents(ctx.db, ctx.campus_id, date.today()) if x["vehicle_id"] == v.id]}


def _vehicle(ctx: Ctx, vehicle_id: int) -> Vehicle:
    v = ctx.db.get(Vehicle, vehicle_id)
    if v is None or v.campus_id != ctx.campus_id:
        raise HTTPException(404, "Vehicle not found")
    return v


def _unique_reg(ctx: Ctx, reg: str, exclude: int | None = None) -> None:
    hit = ctx.db.scalar(select(Vehicle.id).where(Vehicle.campus_id == ctx.campus_id, Vehicle.reg_no == reg))
    if hit and hit != exclude:
        raise HTTPException(409, f"Vehicle {reg} is already registered")


@router.get("/vehicles")
def list_vehicles(include_inactive: bool = False, ctx: Ctx = Depends(require("transport.view"))):
    stmt = select(Vehicle).where(Vehicle.campus_id == ctx.campus_id)
    if not include_inactive:
        stmt = stmt.where(Vehicle.is_active.is_(True))
    return [_vehicle_out(ctx, v) for v in ctx.db.scalars(stmt.order_by(Vehicle.reg_no))]


@router.post("/vehicles", status_code=201)
def create_vehicle(body: VehicleIn, ctx: Ctx = Depends(require("transport.create"))):
    _unique_reg(ctx, body.reg_no)
    v = Vehicle(campus_id=ctx.campus_id, **body.model_dump())
    ctx.db.add(v)
    ctx.db.flush()
    audit_ctx(ctx, "create", "vehicle", v.id, f"Vehicle {v.reg_no} ({v.capacity} seats)")
    ctx.db.commit()
    return _vehicle_out(ctx, v)


@router.put("/vehicles/{vehicle_id}")
def update_vehicle(vehicle_id: int, body: VehicleIn, ctx: Ctx = Depends(require("transport.edit"))):
    v = _vehicle(ctx, vehicle_id)
    _unique_reg(ctx, body.reg_no, v.id)
    routes = ctx.db.scalars(select(TransportRoute).where(TransportRoute.vehicle_id == v.id,
                                                         TransportRoute.is_active.is_(True))).all()
    n = sum(svc.riders(ctx.db, r.id) for r in routes)
    if body.capacity < n:
        raise HTTPException(409, f"{n} students ride this vehicle; the capacity cannot be lower than that")
    if not body.is_active and routes:
        raise HTTPException(409, "Move its routes to another vehicle before deactivating it: " + ", ".join(r.name for r in routes))
    diff = apply_changes(v, body.model_dump())
    audit_ctx(ctx, "update", "vehicle", v.id, f"Vehicle {v.reg_no}", diff)
    ctx.db.commit()
    return _vehicle_out(ctx, v)


# ---------------------------------------------------------------- routes & stops
class StopIn(BaseModel):
    id: int | None = None
    name: str = Field(min_length=2, max_length=120)
    pickup_time: str | None = None
    drop_time: str | None = None
    monthly_fee: Decimal | None = Field(default=None, ge=0, le=1_000_000)

    @field_validator("pickup_time", "drop_time")
    @classmethod
    def _times(cls, v: str | None) -> str | None:
        return _opt_time(v)


class RouteIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    vehicle_id: int | None = None
    monthly_fee: Decimal = Field(ge=0, le=1_000_000)
    morning_departure: str | None = None
    afternoon_departure: str | None = None
    notes: str | None = Field(default=None, max_length=300)
    is_active: bool = True
    stops: list[StopIn] = Field(default_factory=list, max_length=60)

    @field_validator("morning_departure", "afternoon_departure")
    @classmethod
    def _times(cls, v: str | None) -> str | None:
        return _opt_time(v)

    @model_validator(mode="after")
    def _check(self):
        names = [s.name.strip().lower() for s in self.stops]
        if len(set(names)) != len(names):
            raise ValueError("Two stops have the same name")
        return self


def _route(ctx: Ctx, route_id: int) -> TransportRoute:
    r = ctx.db.get(TransportRoute, route_id)
    if r is None or r.campus_id != ctx.campus_id:
        raise HTTPException(404, "Route not found")
    return r


def _route_out(ctx: Ctx, r: TransportRoute) -> dict:
    v = ctx.db.get(Vehicle, r.vehicle_id) if r.vehicle_id else None
    per_stop = dict(ctx.db.execute(select(TransportAssignment.stop_id, func.count()).where(
        TransportAssignment.route_id == r.id, TransportAssignment.status == "active").group_by(TransportAssignment.stop_id)).all())
    return {"id": r.id, "name": r.name, "vehicle_id": r.vehicle_id, "vehicle": v.reg_no if v else None,
            "vehicle_type": v.vehicle_type if v else None, "capacity": v.capacity if v else None,
            "driver_name": v.driver_name if v else None, "driver_phone": v.driver_phone if v else None,
            "monthly_fee": _s(r.monthly_fee), "morning_departure": r.morning_departure,
            "afternoon_departure": r.afternoon_departure, "notes": r.notes, "is_active": r.is_active,
            "riders": svc.riders(ctx.db, r.id),
            "stops": [{"id": s.id, "seq": s.seq, "name": s.name, "pickup_time": s.pickup_time, "drop_time": s.drop_time,
                       "monthly_fee": _s(s.monthly_fee), "riders": per_stop.get(s.id, 0)} for s in r.stops if s.is_active]}


def _check_route(ctx: Ctx, body: RouteIn, r: TransportRoute | None) -> None:
    hit = ctx.db.scalar(select(TransportRoute.id).where(TransportRoute.campus_id == ctx.campus_id,
                                                        func.lower(TransportRoute.name) == body.name.strip().lower()))
    if hit and (r is None or hit != r.id):
        raise HTTPException(409, f"A route named '{body.name}' already exists")
    if body.vehicle_id:
        v = _vehicle(ctx, body.vehicle_id)
        if not v.is_active:
            raise HTTPException(422, f"Vehicle {v.reg_no} is inactive")
        # one vehicle may run several routes (separate trips), so seats are checked per route
        n = svc.riders(ctx.db, r.id) if r else 0
        if n > v.capacity:
            raise HTTPException(409, f"{n} students ride this route but {v.reg_no} has only {v.capacity} seats")
    if r is not None and not body.is_active and svc.riders(ctx.db, r.id):
        raise HTTPException(409, "Students are still assigned to this route; end or move them first")


def _sync_stops(ctx: Ctx, r: TransportRoute, stops: list[StopIn]) -> None:
    existing = {s.id: s for s in r.stops}
    keep = set()
    # park current sequence numbers out of the way, then renumber in the given order
    for i, body in enumerate(stops, start=1):
        data = {"seq": i, "name": body.name.strip(), "pickup_time": body.pickup_time, "drop_time": body.drop_time,
                "monthly_fee": body.monthly_fee, "is_active": True}
        if body.id:
            s = existing.get(body.id)
            if s is None:
                raise HTTPException(422, "A stop does not belong to this route")
            apply_changes(s, data)
            keep.add(s.id)
        else:
            r.stops.append(RouteStop(**data))
    for sid, s in existing.items():
        if sid in keep:
            continue
        used = ctx.db.scalar(select(TransportAssignment.id).where(TransportAssignment.stop_id == sid).limit(1))
        if used and ctx.db.scalar(select(TransportAssignment.id).where(TransportAssignment.stop_id == sid,
                                                                       TransportAssignment.status == "active").limit(1)):
            raise HTTPException(409, f"Students still use the stop '{s.name}'; move them before removing it")
        if used:
            s.is_active, s.seq = False, 1000 + s.id
        else:
            r.stops.remove(s)
    ctx.db.flush()


@router.get("/routes")
def list_routes(include_inactive: bool = False, ctx: Ctx = Depends(require("transport.view"))):
    stmt = select(TransportRoute).where(TransportRoute.campus_id == ctx.campus_id)
    if not include_inactive:
        stmt = stmt.where(TransportRoute.is_active.is_(True))
    return [_route_out(ctx, r) for r in ctx.db.scalars(stmt.order_by(TransportRoute.name))]


@router.post("/routes", status_code=201)
def create_route(body: RouteIn, ctx: Ctx = Depends(require("transport.create"))):
    _check_route(ctx, body, None)
    r = TransportRoute(campus_id=ctx.campus_id, **body.model_dump(exclude={"stops"}))
    r.name = body.name.strip()
    ctx.db.add(r)
    ctx.db.flush()
    _sync_stops(ctx, r, body.stops)
    audit_ctx(ctx, "create", "transport_route", r.id, f"Route {r.name} with {len(body.stops)} stop(s)")
    ctx.db.commit()
    return _route_out(ctx, r)


@router.put("/routes/{route_id}")
def update_route(route_id: int, body: RouteIn, ctx: Ctx = Depends(require("transport.edit"))):
    r = _route(ctx, route_id)
    _check_route(ctx, body, r)
    diff = apply_changes(r, {**body.model_dump(exclude={"stops"}), "name": body.name.strip()})
    _sync_stops(ctx, r, body.stops)
    audit_ctx(ctx, "update", "transport_route", r.id, f"Route {r.name}", diff)
    ctx.db.commit()
    ctx.db.refresh(r)
    return _route_out(ctx, r)


# ---------------------------------------------------------------- assignments
def _assignment_out(ctx: Ctx, a: TransportAssignment) -> dict:
    st = ctx.db.get(Student, a.student_id)
    enr = active_enrollment(st)
    sec = ctx.db.get(Section, enr.section_id) if enr else None
    return {"id": a.id, "student_id": st.id, "student": st.full_name, "admission_no": st.admission_no,
            "father_name": st.father_name, "parent_phone": st.parent_phone, "class": sec.label if sec else None,
            "route_id": a.route_id, "route": a.route.name, "stop_id": a.stop_id,
            "stop": a.stop.name if a.stop else None, "pickup_time": a.stop.pickup_time if a.stop else None,
            "drop_time": a.stop.drop_time if a.stop else None, "pickup": a.pickup, "drop": a.drop,
            "start_date": a.start_date, "end_date": a.end_date, "monthly_fee": _s(a.monthly_fee), "status": a.status,
            "end_reason": a.end_reason, "student_status": st.status}


def _assignment(ctx: Ctx, a_id: int) -> TransportAssignment:
    a = ctx.db.get(TransportAssignment, a_id)
    if a is None or a.campus_id != ctx.campus_id:
        raise HTTPException(404, "Assignment not found")
    return a


def _stop(ctx: Ctx, route: TransportRoute, stop_id: int | None) -> RouteStop | None:
    if stop_id is None:
        return None
    s = ctx.db.get(RouteStop, stop_id)
    if s is None or s.route_id != route.id or not s.is_active:
        raise HTTPException(422, "The stop is not on this route")
    return s


@router.get("/assignments")
def list_assignments(route_id: int | None = None, status: str = "active", q: str | None = None,
                     page: int = 1, page_size: int = 100, ctx: Ctx = Depends(require("transport.view"))):
    stmt = select(TransportAssignment).join(Student, Student.id == TransportAssignment.student_id)\
        .where(TransportAssignment.campus_id == ctx.campus_id)
    if status != "all":
        stmt = stmt.where(TransportAssignment.status == status)
    if route_id:
        stmt = stmt.where(TransportAssignment.route_id == route_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Student.first_name.ilike(like), Student.last_name.ilike(like),
                              Student.admission_no.ilike(like), Student.father_name.ilike(like)))
    rows, total = paginate(ctx.db, stmt.order_by(Student.first_name, Student.last_name), page, page_size)
    return {"items": [_assignment_out(ctx, a) for a in rows], "total": total}


class AssignIn(BaseModel):
    student_id: int
    route_id: int
    stop_id: int | None = None
    start_date: date
    monthly_fee: Decimal | None = Field(default=None, ge=0, le=1_000_000)
    pickup: bool = True
    drop: bool = True


@router.post("/assignments", status_code=201)
def assign(body: AssignIn, ctx: Ctx = Depends(require("transport.create"))):
    st = ctx.db.get(Student, body.student_id)
    if st is None or st.campus_id != ctx.campus_id or st.deleted_at:
        raise HTTPException(404, "Student not found")
    r = _route(ctx, body.route_id)
    a = svc.assign(ctx.db, campus_id=ctx.campus_id, student=st, route=r, stop=_stop(ctx, r, body.stop_id),
                   start_date=body.start_date, monthly_fee=body.monthly_fee, pickup=body.pickup, drop=body.drop,
                   user_id=ctx.user.id)
    audit_ctx(ctx, "create", "transport_assignment", a.id,
              f"{st.full_name} ({st.admission_no}) on {r.name} from {a.start_date:%d-%m-%Y}, fee {a.monthly_fee}")
    ctx.db.commit()
    return _assignment_out(ctx, a)


class AssignmentEditIn(BaseModel):
    stop_id: int | None = None
    monthly_fee: Decimal = Field(ge=0, le=1_000_000)
    pickup: bool = True
    drop: bool = True


@router.put("/assignments/{a_id}")
def edit_assignment(a_id: int, body: AssignmentEditIn, ctx: Ctx = Depends(require("transport.edit"))):
    a = _assignment(ctx, a_id)
    if a.status != "active":
        raise HTTPException(409, "This assignment has ended")
    if not (body.pickup or body.drop):
        raise HTTPException(422, "Choose pick-up, drop-off or both")
    stop = _stop(ctx, a.route, body.stop_id)
    diff = apply_changes(a, {"stop_id": stop.id if stop else None, "monthly_fee": q(body.monthly_fee),
                             "pickup": body.pickup, "drop": body.drop})
    audit_ctx(ctx, "update", "transport_assignment", a.id, f"Transport of student #{a.student_id}", diff)
    ctx.db.commit()
    return _assignment_out(ctx, a)


class ChangeIn(BaseModel):
    route_id: int
    stop_id: int | None = None
    on: date
    monthly_fee: Decimal | None = Field(default=None, ge=0, le=1_000_000)
    pickup: bool = True
    drop: bool = True


@router.post("/assignments/{a_id}/change")
def change_route(a_id: int, body: ChangeIn, ctx: Ctx = Depends(require("transport.edit"))):
    a = _assignment(ctx, a_id)
    r = _route(ctx, body.route_id)
    if r.id == a.route_id:
        raise HTTPException(422, "Choose a different route (edit the assignment to change the stop)")
    new = svc.change_route(ctx.db, a, route=r, stop=_stop(ctx, r, body.stop_id), on=body.on,
                           monthly_fee=body.monthly_fee, pickup=body.pickup, drop=body.drop, user_id=ctx.user.id)
    audit_ctx(ctx, "update", "transport_assignment", new.id,
              f"Student #{a.student_id} moved from {a.route.name} to {r.name} on {body.on:%d-%m-%Y}")
    ctx.db.commit()
    return _assignment_out(ctx, new)


class EndIn(BaseModel):
    end_date: date
    reason: str | None = Field(default=None, max_length=200)


@router.post("/assignments/{a_id}/end")
def end_assignment(a_id: int, body: EndIn, ctx: Ctx = Depends(require("transport.edit"))):
    a = svc.end(ctx.db, _assignment(ctx, a_id), body.end_date, body.reason)
    audit_ctx(ctx, "update", "transport_assignment", a.id,
              f"Transport of student #{a.student_id} on {a.route.name} ended {a.end_date:%d-%m-%Y}")
    ctx.db.commit()
    return _assignment_out(ctx, a)


@router.get("/students/{student_id}")
def student_transport(student_id: int, ctx: Ctx = Depends(require("students.view"))):
    st = ctx.get_student(student_id, include_deleted=True)
    rows = ctx.db.scalars(select(TransportAssignment).where(TransportAssignment.student_id == st.id)
                          .order_by(TransportAssignment.start_date.desc(), TransportAssignment.id.desc()))
    return [_assignment_out(ctx, a) for a in rows]


# ---------------------------------------------------------------- expenses
class ExpenseIn(BaseModel):
    vehicle_id: int
    expense_date: date
    kind: str
    description: str = Field(min_length=2, max_length=200)
    amount: Decimal = Field(gt=0, le=100_000_000)
    account_id: int
    category_id: int | None = None
    litres: Decimal | None = Field(default=None, gt=0, le=100_000)
    odometer_km: int | None = Field(default=None, ge=0, le=10_000_000)
    vendor: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _check(self):
        if self.kind not in EXPENSE_KINDS:
            raise ValueError("Unknown expense type")
        if self.expense_date > date.today():
            raise ValueError("The date cannot be in the future")
        return self


def _expense_out(ctx: Ctx, e: VehicleExpense) -> dict:
    v = ctx.db.get(Vehicle, e.vehicle_id)
    acct = ctx.db.get(MoneyAccount, e.account_id) if e.account_id else None
    return {"id": e.id, "vehicle_id": e.vehicle_id, "reg_no": v.reg_no, "expense_date": e.expense_date, "kind": e.kind,
            "description": e.description, "amount": _s(e.amount), "litres": _s(e.litres), "odometer_km": e.odometer_km,
            "vendor": e.vendor, "account": acct.name if acct else None, "status": e.status,
            "cancel_reason": e.cancel_reason}


@router.get("/accounts")
def payment_accounts(ctx: Ctx = Depends(require("transport.create"))):
    """Active money accounts (names only, no balances) to say what paid a vehicle expense."""
    return [{"id": a.id, "name": a.name, "account_type": a.account_type} for a in ctx.db.scalars(
        select(MoneyAccount).where(MoneyAccount.campus_id == ctx.campus_id, MoneyAccount.is_active.is_(True))
        .order_by(MoneyAccount.id))]


@router.get("/expenses")
def list_expenses(vehicle_id: int | None = None, date_from: date | None = None, date_to: date | None = None,
                  page: int = 1, page_size: int = 50, ctx: Ctx = Depends(require("transport.view"))):
    conds = [VehicleExpense.campus_id == ctx.campus_id]
    if vehicle_id:
        conds.append(VehicleExpense.vehicle_id == vehicle_id)
    if date_from:
        conds.append(VehicleExpense.expense_date >= date_from)
    if date_to:
        conds.append(VehicleExpense.expense_date <= date_to)
    stmt = select(VehicleExpense).where(*conds)
    rows, total = paginate(ctx.db, stmt.order_by(VehicleExpense.expense_date.desc(), VehicleExpense.id.desc()), page, page_size)
    sums = ctx.db.execute(select(VehicleExpense.kind, func.sum(VehicleExpense.amount))
                          .where(*conds, VehicleExpense.status == "posted").group_by(VehicleExpense.kind)).all()
    return {"items": [_expense_out(ctx, e) for e in rows], "total": total,
            "by_kind": {k: str(q(v)) for k, v in sums}}


@router.post("/expenses", status_code=201)
def create_expense(body: ExpenseIn, ctx: Ctx = Depends(require("transport.create"))):
    v = _vehicle(ctx, body.vehicle_id)
    e = svc.record_expense(ctx.db, campus_id=ctx.campus_id, vehicle=v, expense_date=body.expense_date, kind=body.kind,
                           description=body.description.strip(), amount=body.amount, account_id=body.account_id,
                           category_id=body.category_id, litres=body.litres, odometer_km=body.odometer_km,
                           vendor=(body.vendor or "").strip() or None, user_id=ctx.user.id)
    audit_ctx(ctx, "create", "vehicle_expense", e.id, f"{v.reg_no}: {e.kind} {e.amount}")
    ctx.db.commit()
    return _expense_out(ctx, e)


class CancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/expenses/{expense_id}/cancel")
def cancel_expense(expense_id: int, body: CancelIn, ctx: Ctx = Depends(require("transport.delete"))):
    e = ctx.db.get(VehicleExpense, expense_id)
    if e is None or e.campus_id != ctx.campus_id:
        raise HTTPException(404, "Expense not found")
    e = svc.cancel_expense(ctx.db, e, body.reason.strip(), ctx.user.id)
    audit_ctx(ctx, "delete", "vehicle_expense", e.id, f"Cancelled vehicle expense {e.amount}: {e.cancel_reason}")
    ctx.db.commit()
    return _expense_out(ctx, e)


# ---------------------------------------------------------------- printouts
def _riders_by_route(ctx: Ctx, route_id: int | None) -> list[tuple[TransportRoute, list[dict]]]:
    stmt = select(TransportRoute).where(TransportRoute.campus_id == ctx.campus_id, TransportRoute.is_active.is_(True))
    if route_id:
        stmt = stmt.where(TransportRoute.id == route_id)
    out = []
    for r in ctx.db.scalars(stmt.order_by(TransportRoute.name)):
        rows = [_assignment_out(ctx, a) for a in ctx.db.scalars(select(TransportAssignment).where(
            TransportAssignment.route_id == r.id, TransportAssignment.status == "active"))]
        seq = {s.id: s.seq for s in r.stops}
        rows.sort(key=lambda x: (seq.get(x["stop_id"], 999), x["student"]))
        out.append((r, rows))
    return out


@router.get("/riders.pdf")
def riders_pdf(route_id: int | None = None, ctx: Ctx = Depends(require("transport.print"))):
    page = landscape(A4)
    width = page[0] - 20 * mm
    flow: list = []
    data = _riders_by_route(ctx, route_id)
    if not data:
        raise HTTPException(404, "No active routes")
    for i, (r, rows) in enumerate(data):
        if i:
            flow.append(PageBreak())
        v = ctx.db.get(Vehicle, r.vehicle_id) if r.vehicle_id else None
        flow += letterhead(ctx.db, ctx.campus_id, f"Transport route: {r.name}", width)
        info = (f"Vehicle: <b>{v.reg_no if v else '—'}</b> ({v.capacity if v else '—'} seats) &nbsp; Driver: "
                f"<b>{(v.driver_name or '—') if v else '—'}</b> {(v.driver_phone or '') if v else ''} &nbsp; "
                f"Conductor: {(v.conductor_name or '—') if v else '—'} &nbsp; Morning: {r.morning_departure or '—'} "
                f"&nbsp; Afternoon: {r.afternoon_departure or '—'} &nbsp; Students: <b>{len(rows)}</b>")
        flow += [Paragraph(info, NORMAL), Spacer(1, 3 * mm)]
        table = [["#", "Student", "Adm. no.", "Class", "Father", "Parent phone", "Stop", "Pick-up", "Drop", "Signature"]]
        for n, x in enumerate(rows, start=1):
            table.append([n, Paragraph(x["student"], SMALL), x["admission_no"], x["class"] or "",
                          Paragraph(x["father_name"] or "", SMALL), x["parent_phone"] or "",
                          Paragraph(x["stop"] or "—", SMALL), (x["pickup_time"] or "") if x["pickup"] else "no",
                          (x["drop_time"] or "") if x["drop"] else "no", ""])
        widths = [8, 44, 28, 25, 40, 28, 46, 16, 16, 25]
        scale = width / (sum(widths) * mm)
        t = Table(table, colWidths=[w * mm * scale for w in widths], repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GRID), ("BACKGROUND", (0, 0), (-1, 0), HEAD),
                               ("FONTSIZE", (0, 0), (-1, -1), 8), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        flow.append(t)
    return Response(build(flow, pagesize=page), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="transport-riders.pdf"'})


@router.get("/riders.xlsx")
def riders_xlsx(route_id: int | None = None, ctx: Ctx = Depends(require("transport.export"))):
    wb = export.workbook()
    for r, rows in _riders_by_route(ctx, route_id):
        export.add_sheet(wb, r.name, ["Student", "Adm. no.", "Class", "Father", "Parent phone", "Stop", "Pick-up",
                                      "Drop", "Since", "Monthly fee"],
                         [[x["student"], x["admission_no"], x["class"], x["father_name"], x["parent_phone"], x["stop"],
                           x["pickup_time"] if x["pickup"] else "no", x["drop_time"] if x["drop"] else "no",
                           x["start_date"], Decimal(x["monthly_fee"])] for x in rows],
                         money_cols={9}, subtitle=f"{len(rows)} students · {date.today():%d-%m-%Y}",
                         total_row=["Total", "", "", "", "", "", "", "", "", sum((Decimal(x["monthly_fee"]) for x in rows), Decimal(0))])
    if not wb.sheetnames:
        raise HTTPException(404, "No active routes")
    return export.xlsx_response(wb, "transport-riders.xlsx")
