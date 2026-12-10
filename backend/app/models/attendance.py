"""Student / employee attendance, corrections and the school calendar."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import CampusMixin, IdMixin, TimestampMixin

ATTENDANCE_STATUSES = ("present", "absent", "leave", "late", "half_day", "holiday")


class StudentAttendance(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "student_attendance"
    __table_args__ = (UniqueConstraint("student_id", "date"),)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id"), index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(10))
    remarks: Mapped[str | None] = mapped_column(String(200))
    marked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    parent_notified: Mapped[bool] = mapped_column(Boolean, default=False)


class EmployeeAttendance(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "employee_attendance"
    __table_args__ = (UniqueConstraint("employee_id", "date"),)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(10))
    check_in: Mapped[str | None] = mapped_column(String(5))
    check_out: Mapped[str | None] = mapped_column(String(5))
    remarks: Mapped[str | None] = mapped_column(String(200))
    marked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AttendanceCorrection(IdMixin, TimestampMixin, CampusMixin, Base):
    """Change to an already-locked attendance record; applied only on approval."""

    __tablename__ = "attendance_corrections"
    kind: Mapped[str] = mapped_column(String(10))  # student | employee
    attendance_id: Mapped[int] = mapped_column(index=True)
    old_status: Mapped[str] = mapped_column(String(10))
    new_status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending|approved|rejected
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(String(300))


class CalendarEvent(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "calendar_events"
    title: Mapped[str] = mapped_column(String(200))
    title_ur: Mapped[str | None] = mapped_column(String(200))
    event_type: Mapped[str] = mapped_column(String(30), index=True)
    # holiday | national_holiday | islamic | exam | ptm | sports | event | meeting | session | custom
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date)
    is_holiday: Mapped[bool] = mapped_column(Boolean, default=False)
    is_tentative: Mapped[bool] = mapped_column(Boolean, default=False)  # moon-sighting dependent
    description: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
