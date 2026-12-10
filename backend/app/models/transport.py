"""Transport: vehicles (with driver and document expiry dates), routes with ordered stops,
student assignments and a vehicle expense log.

* A student has at most one active assignment (partial unique index); the assignment's monthly
  fee is charged on the student's monthly fee voucher under the TRANSPORT fee head.
* A route never carries more students than its vehicle's seats (checked when assigning).
* Vehicle expenses paid from a money account are posted to accounts exactly once
  (source ``vehicle_expense``); cancelling one adds a reversing entry.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import ZERO, CampusMixin, IdMixin, Money, TimestampMixin

VEHICLE_TYPES = ("bus", "coaster", "van", "car", "rickshaw", "other")
VEHICLE_OWNERSHIP = ("school", "contract")
EXPENSE_KINDS = ("fuel", "maintenance", "repair", "tyres", "token_tax", "insurance", "fitness", "other")
# document fields checked for upcoming expiry: field -> label
VEHICLE_DOCUMENTS = {"fitness_expiry": "Fitness certificate", "insurance_expiry": "Insurance",
                     "route_permit_expiry": "Route permit", "driver_license_expiry": "Driver's licence"}


class Vehicle(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "transport_vehicles"
    __table_args__ = (UniqueConstraint("campus_id", "reg_no"),
                      CheckConstraint("capacity > 0", name="capacity_positive"))
    reg_no: Mapped[str] = mapped_column(String(20))
    vehicle_type: Mapped[str] = mapped_column(String(10), default="van")
    make_model: Mapped[str | None] = mapped_column(String(80))
    capacity: Mapped[int] = mapped_column(Integer)
    ownership: Mapped[str] = mapped_column(String(10), default="school")
    driver_name: Mapped[str | None] = mapped_column(String(150))
    driver_phone: Mapped[str | None] = mapped_column(String(30))
    driver_cnic: Mapped[str | None] = mapped_column(String(20))
    driver_license_no: Mapped[str | None] = mapped_column(String(40))
    driver_license_expiry: Mapped[date | None] = mapped_column(Date)
    conductor_name: Mapped[str | None] = mapped_column(String(150))
    conductor_phone: Mapped[str | None] = mapped_column(String(30))
    fitness_expiry: Mapped[date | None] = mapped_column(Date)
    insurance_expiry: Mapped[date | None] = mapped_column(Date)
    route_permit_expiry: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class TransportRoute(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "transport_routes"
    __table_args__ = (UniqueConstraint("campus_id", "name"),
                      CheckConstraint("monthly_fee >= 0", name="fee_nonneg"))
    name: Mapped[str] = mapped_column(String(80))
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("transport_vehicles.id", ondelete="SET NULL"),
                                                   index=True)
    monthly_fee: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    morning_departure: Mapped[str | None] = mapped_column(String(5))
    afternoon_departure: Mapped[str | None] = mapped_column(String(5))
    notes: Mapped[str | None] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    stops: Mapped[list[RouteStop]] = relationship(back_populates="route", order_by="RouteStop.seq",
                                                  cascade="all, delete-orphan")


class RouteStop(IdMixin, TimestampMixin, Base):
    __tablename__ = "transport_stops"
    __table_args__ = (CheckConstraint("monthly_fee IS NULL OR monthly_fee >= 0", name="fee_nonneg"),)
    route_id: Mapped[int] = mapped_column(ForeignKey("transport_routes.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    pickup_time: Mapped[str | None] = mapped_column(String(5))
    drop_time: Mapped[str | None] = mapped_column(String(5))
    monthly_fee: Mapped[Decimal | None] = mapped_column(Money)  # overrides the route fee
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    route: Mapped[TransportRoute] = relationship(back_populates="stops")


class TransportAssignment(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "transport_assignments"
    __table_args__ = (
        CheckConstraint("monthly_fee >= 0", name="fee_nonneg"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="end_after_start"),
        Index("uq_transport_assignments_active_student", "student_id", unique=True,
              postgresql_where=text("status = 'active'"), sqlite_where=text("status = 'active'")),
    )
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="RESTRICT"), index=True)
    route_id: Mapped[int] = mapped_column(ForeignKey("transport_routes.id", ondelete="RESTRICT"), index=True)
    stop_id: Mapped[int | None] = mapped_column(ForeignKey("transport_stops.id", ondelete="SET NULL"))
    pickup: Mapped[bool] = mapped_column(Boolean, default=True)
    drop: Mapped[bool] = mapped_column(Boolean, default=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    monthly_fee: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    status: Mapped[str] = mapped_column(String(10), default="active", index=True)  # active | ended
    end_reason: Mapped[str | None] = mapped_column(String(200))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    route: Mapped[TransportRoute] = relationship()
    stop: Mapped[RouteStop | None] = relationship()


class VehicleExpense(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "transport_expenses"
    __table_args__ = (CheckConstraint("amount > 0", name="amount_positive"),
                      CheckConstraint("litres IS NULL OR litres > 0", name="litres_positive"))
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("transport_vehicles.id", ondelete="RESTRICT"), index=True)
    expense_date: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(12))
    description: Mapped[str] = mapped_column(String(200))
    amount: Mapped[Decimal] = mapped_column(Money)
    litres: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    odometer_km: Mapped[int | None] = mapped_column(Integer)
    vendor: Mapped[str | None] = mapped_column(String(120))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("finance_accounts.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(10), default="posted", index=True)  # posted | cancelled
    cancel_reason: Mapped[str | None] = mapped_column(String(200))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
