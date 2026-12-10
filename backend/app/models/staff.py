"""Staff management beyond the core employee record: employment documents, leave,
performance evaluations and resignation / termination records."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import CampusMixin, IdMixin, TimestampMixin

LEAVE_STATUSES = ("pending", "approved", "rejected", "cancelled")
SEPARATION_KINDS = ("resignation", "termination", "retirement", "contract_end")

# code, name, Urdu name, days per year (0 = no yearly limit), paid
DEFAULT_LEAVE_TYPES = (
    ("CL", "Casual leave", "اتفاقی رخصت", 10, True),
    ("SL", "Sick leave", "بیماری کی رخصت", 8, True),
    ("ML", "Maternity leave", "زچگی کی رخصت", 90, True),
    ("UL", "Leave without pay", "بلا تنخواہ رخصت", 0, False),
)

# key, label, maximum score
DEFAULT_EVALUATION_CRITERIA = (
    ("knowledge", "Subject knowledge", 5),
    ("planning", "Lesson planning & preparation", 5),
    ("delivery", "Teaching methods & delivery", 5),
    ("management", "Classroom management & discipline", 5),
    ("assessment", "Assessment, homework & feedback", 5),
    ("punctuality", "Punctuality & attendance", 5),
    ("conduct", "Professional conduct & teamwork", 5),
)


class EmployeeDocument(IdMixin, TimestampMixin, Base):
    __tablename__ = "employee_documents"
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[str] = mapped_column(String(40))  # cnic|degree|experience_letter|contract|other
    title: Mapped[str | None] = mapped_column(String(150))
    file_path: Mapped[str] = mapped_column(String(300))
    original_name: Mapped[str] = mapped_column(String(200))
    mime_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(Integer)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class LeaveType(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "leave_types"
    __table_args__ = (UniqueConstraint("campus_id", "code"),
                      CheckConstraint("days_per_year >= 0 AND days_per_year <= 366", name="days_range"))
    code: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(60))
    name_ur: Mapped[str | None] = mapped_column(String(60))
    days_per_year: Mapped[int] = mapped_column(Integer, default=0)  # 0 = no yearly limit
    is_paid: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class LeaveApplication(IdMixin, TimestampMixin, CampusMixin, Base):
    """A leave request. Approval writes staff attendance for each working day in the range
    ("leave" when paid, "absent" when unpaid); `attendance_log` remembers what was there before
    so cancelling restores it exactly."""

    __tablename__ = "leave_applications"
    __table_args__ = (UniqueConstraint("campus_id", "leave_no"),
                      CheckConstraint("end_date >= start_date", name="dates_ordered"),
                      CheckConstraint("days > 0", name="days_positive"))
    leave_no: Mapped[str] = mapped_column(String(20))
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    leave_type_id: Mapped[int] = mapped_column(ForeignKey("leave_types.id", ondelete="RESTRICT"), index=True)
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date)
    days: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    applied_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(String(300))
    attendance_log: Mapped[dict] = mapped_column(JSON, default=dict)  # {"YYYY-MM-DD": previous status|None}


class StaffEvaluation(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "staff_evaluations"
    __table_args__ = (CheckConstraint("percent >= 0 AND percent <= 100", name="percent_range"),)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    eval_date: Mapped[date] = mapped_column(Date, index=True)
    period_label: Mapped[str] = mapped_column(String(40))  # e.g. "December 2026", "Term 1"
    scores: Mapped[list] = mapped_column(JSON, default=list)  # [{key, label, max, score}]
    percent: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    strengths: Mapped[str | None] = mapped_column(Text)
    improvements: Mapped[str | None] = mapped_column(Text)
    remarks: Mapped[str | None] = mapped_column(Text)
    evaluator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class EmployeeSeparation(IdMixin, TimestampMixin, CampusMixin, Base):
    """Resignation, termination, retirement or end of contract. Cancelling (e.g. a withdrawn
    resignation) keeps the record with `cancelled_at` set and makes the employee active again."""

    __tablename__ = "employee_separations"
    __table_args__ = (CheckConstraint("last_working_day >= notice_date", name="dates_ordered"),)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    notice_date: Mapped[date] = mapped_column(Date)
    last_working_day: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text)
    clearance_notes: Mapped[str | None] = mapped_column(Text)
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(300))
