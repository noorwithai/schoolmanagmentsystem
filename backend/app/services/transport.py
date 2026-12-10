"""Transport rules: seat capacity, one active assignment per student, the monthly transport fee
charged on fee vouchers, document-expiry alerts and vehicle expenses posted to accounts."""
from __future__ import annotations

import calendar
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, or_, select

from app.models import FeeHead, Student
from app.models.transport import (
    VEHICLE_DOCUMENTS,
    RouteStop,
    TransportAssignment,
    TransportRoute,
    Vehicle,
    VehicleExpense,
)
from app.services import finance
from app.services.fees import q


def fee_head(db, campus_id: int) -> FeeHead | None:
    return db.scalar(select(FeeHead).where(FeeHead.campus_id == campus_id, FeeHead.code == "TRANSPORT"))


def month_bounds(period: str) -> tuple[date, date]:
    y, m = map(int, period.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def monthly_fee_for(db, student_id: int, period: str) -> Decimal | None:
    """The transport fee for a month, or None when the student used no school transport in it.
    A full month is charged for any assignment covering at least one day of the month; if the
    route changed during the month, the later assignment's fee applies."""
    start, end = month_bounds(period)
    a = db.scalar(select(TransportAssignment).where(
        TransportAssignment.student_id == student_id, TransportAssignment.start_date <= end,
        or_(TransportAssignment.end_date.is_(None), TransportAssignment.end_date >= start))
        .order_by(TransportAssignment.start_date.desc(), TransportAssignment.id.desc()).limit(1))
    return q(a.monthly_fee) if a else None


def riders(db, route_id: int) -> int:
    stmt = select(func.count()).select_from(TransportAssignment).where(
        TransportAssignment.route_id == route_id, TransportAssignment.status == "active")
    return db.scalar(stmt) or 0


def check_capacity(db, route: TransportRoute, extra: int = 1) -> None:
    if route.vehicle_id is None:
        return
    v = db.get(Vehicle, route.vehicle_id)
    n = riders(db, route.id)
    if n + extra > v.capacity:
        raise HTTPException(409, f"{route.name} is full: {v.reg_no} has {v.capacity} seats and {n} students assigned")


def default_fee(route: TransportRoute, stop: RouteStop | None) -> Decimal:
    return q(stop.monthly_fee if stop is not None and stop.monthly_fee is not None else route.monthly_fee)


def assign(db, *, campus_id: int, student: Student, route: TransportRoute, stop: RouteStop | None,
           start_date: date, monthly_fee: Decimal | None, pickup: bool, drop: bool,
           user_id: int | None) -> TransportAssignment:
    if student.status != "active":
        raise HTTPException(422, f"{student.full_name} is not an active student")
    if not route.is_active:
        raise HTTPException(422, f"Route {route.name} is inactive")
    if stop is not None and stop.route_id != route.id:
        raise HTTPException(422, "The stop is not on this route")
    if not (pickup or drop):
        raise HTTPException(422, "Choose pick-up, drop-off or both")
    current = db.scalar(select(TransportAssignment).where(TransportAssignment.student_id == student.id,
                                                          TransportAssignment.status == "active").with_for_update())
    if current is not None:
        raise HTTPException(409, f"{student.full_name} already uses {current.route.name}; change the route instead")
    check_capacity(db, route)
    a = TransportAssignment(campus_id=campus_id, student_id=student.id, route_id=route.id,
                            stop_id=stop.id if stop else None, pickup=pickup, drop=drop, start_date=start_date,
                            monthly_fee=q(monthly_fee) if monthly_fee is not None else default_fee(route, stop),
                            status="active", created_by_id=user_id)
    db.add(a)
    db.flush()
    return a


def end(db, a: TransportAssignment, end_date: date, reason: str | None) -> TransportAssignment:
    a = db.scalar(select(TransportAssignment).where(TransportAssignment.id == a.id).with_for_update())
    if a.status != "active":
        raise HTTPException(409, "This assignment has already ended")
    if end_date < a.start_date:
        raise HTTPException(422, "The end date is before the start date")
    a.status, a.end_date, a.end_reason = "ended", end_date, reason
    db.flush()
    return a


def change_route(db, a: TransportAssignment, *, route: TransportRoute, stop: RouteStop | None, on: date,
                 monthly_fee: Decimal | None, pickup: bool, drop: bool, user_id: int | None) -> TransportAssignment:
    if on <= a.start_date:
        raise HTTPException(422, "The change date must be after the current assignment started")
    student = db.get(Student, a.student_id)
    end(db, a, on - timedelta(days=1), f"Moved to {route.name}")
    return assign(db, campus_id=a.campus_id, student=student, route=route, stop=stop, start_date=on,
                  monthly_fee=monthly_fee, pickup=pickup, drop=drop, user_id=user_id)


def expiring_documents(db, campus_id: int, today: date, within_days: int = 30) -> list[dict]:
    out = []
    limit = today + timedelta(days=within_days)
    for v in db.scalars(select(Vehicle).where(Vehicle.campus_id == campus_id, Vehicle.is_active.is_(True))):
        for field, label in VEHICLE_DOCUMENTS.items():
            d = getattr(v, field)
            if d is not None and d <= limit:
                out.append({"vehicle_id": v.id, "reg_no": v.reg_no, "document": label, "expires_on": d,
                            "days_left": (d - today).days, "expired": d < today})
    return sorted(out, key=lambda x: x["expires_on"])


def record_expense(db, *, campus_id: int, vehicle: Vehicle, expense_date: date, kind: str, description: str,
                   amount: Decimal, account_id: int, category_id: int | None, litres: Decimal | None, odometer_km: int | None,
                   vendor: str | None, user_id: int | None) -> VehicleExpense:
    acct = finance.get_account(db, campus_id, account_id)
    cat = finance.module_expense_category(db, campus_id, category_id, "TRANSPORT_EXP")
    e = VehicleExpense(campus_id=campus_id, vehicle_id=vehicle.id, expense_date=expense_date, kind=kind,
                       description=description, amount=q(amount), litres=litres, odometer_km=odometer_km,
                       vendor=vendor, account_id=acct.id, status="posted", created_by_id=user_id)
    db.add(e)
    db.flush()
    finance.post_system(db, campus_id=campus_id, source_type="vehicle_expense", source_id=e.id,
                        entry_date=expense_date, kind="expense", account_id=acct.id,
                        category_id=cat.id, amount_out=e.amount,
                        party=vendor, description=f"{vehicle.reg_no}: {kind.replace('_', ' ')} – {description}",
                        user_id=user_id)
    return e


def cancel_expense(db, e: VehicleExpense, reason: str, user_id: int | None) -> VehicleExpense:
    e = db.scalar(select(VehicleExpense).where(VehicleExpense.id == e.id).with_for_update())
    if e.status != "posted":
        raise HTTPException(409, "This expense is already cancelled")
    finance.reverse_source(db, e.campus_id, "vehicle_expense", e.id, reason, user_id)
    e.status, e.cancel_reason, e.cancelled_at = "cancelled", reason, datetime.now(UTC)
    db.flush()
    return e
