"""Timetable: bell schedule (assembly, periods, breaks), rooms, weekly period allocations per
section and subject, the weekly timetable itself and daily substitutions.

Clashes are impossible at the database level: a teacher or a room can hold only one
section in a given weekday + period (partial unique indexes), and a substitute only one
period at a time on a date."""
from __future__ import annotations

from datetime import date

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import CampusMixin, IdMixin, TimestampMixin

PERIOD_KINDS = ("assembly", "period", "break")
ROOM_KINDS = ("classroom", "lab", "hall", "library", "ground", "other")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DEFAULT_WORKING_DAYS = (0, 1, 2, 3, 4, 5)  # Monday–Saturday


class Room(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "rooms"
    __table_args__ = (UniqueConstraint("campus_id", "name"),
                      CheckConstraint("capacity >= 0", name="capacity_nonneg"))
    name: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(20), default="classroom")
    capacity: Mapped[int] = mapped_column(Integer, default=40)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class BellPeriod(IdMixin, TimestampMixin, CampusMixin, Base):
    """One slot of the school day. Times are "HH:MM" (24 h), so string order = time order."""

    __tablename__ = "bell_periods"
    __table_args__ = (UniqueConstraint("campus_id", "seq"),
                      CheckConstraint("end_time > start_time", name="times_ordered"))
    seq: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(10), default="period")
    start_time: Mapped[str] = mapped_column(String(5))
    end_time: Mapped[str] = mapped_column(String(5))


class TimetableAllocation(IdMixin, TimestampMixin, CampusMixin, Base):
    """How many periods a week a subject gets in a section, who teaches it and where."""

    __tablename__ = "timetable_allocations"
    __table_args__ = (UniqueConstraint("session_id", "section_id", "subject_id"),
                      CheckConstraint("periods_per_week > 0 AND periods_per_week <= 48", name="periods_range"))
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    room_id: Mapped[int | None] = mapped_column(ForeignKey("rooms.id", ondelete="SET NULL"))
    periods_per_week: Mapped[int] = mapped_column(Integer)


_TEACHER_WHERE = "employee_id IS NOT NULL"
_ROOM_WHERE = "room_id IS NOT NULL"


class TimetableEntry(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "timetable_entries"
    __table_args__ = (
        UniqueConstraint("session_id", "section_id", "weekday", "period_id"),
        CheckConstraint("weekday >= 0 AND weekday <= 6", name="weekday_range"),
        Index("uq_timetable_entries_teacher_slot", "session_id", "employee_id", "weekday", "period_id",
              unique=True, postgresql_where=text(_TEACHER_WHERE), sqlite_where=text(_TEACHER_WHERE)),
        Index("uq_timetable_entries_room_slot", "session_id", "room_id", "weekday", "period_id",
              unique=True, postgresql_where=text(_ROOM_WHERE), sqlite_where=text(_ROOM_WHERE)),
    )
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    weekday: Mapped[int] = mapped_column(Integer)
    period_id: Mapped[int] = mapped_column(ForeignKey("bell_periods.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    room_id: Mapped[int | None] = mapped_column(ForeignKey("rooms.id", ondelete="SET NULL"))
    locked: Mapped[bool] = mapped_column(Boolean, default=False)  # placed by hand: kept by the generator


class Substitution(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "timetable_substitutions"
    __table_args__ = (UniqueConstraint("on_date", "entry_id"),
                      UniqueConstraint("on_date", "period_id", "substitute_id"))
    on_date: Mapped[date] = mapped_column(Date, index=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("timetable_entries.id", ondelete="CASCADE"))
    period_id: Mapped[int] = mapped_column(ForeignKey("bell_periods.id", ondelete="CASCADE"))
    absent_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"))
    substitute_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str | None] = mapped_column(String(200))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
