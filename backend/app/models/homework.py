"""Homework & school diary: daily homework, classwork, holiday homework and weekly / monthly
learning plans per section and subject, with attachments, submission tracking and feedback."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import CampusMixin, IdMixin, TimestampMixin

HOMEWORK_KINDS = ("homework", "classwork", "holiday", "weekly_plan", "monthly_plan")
SUBMISSION_STATUSES = ("submitted", "late", "incomplete", "not_submitted", "excused")
KIND_LABELS = {"homework": "Homework", "classwork": "Classwork", "holiday": "Holiday homework",
               "weekly_plan": "Weekly learning plan", "monthly_plan": "Monthly learning plan"}


class Homework(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "homework"
    __table_args__ = (CheckConstraint("due_date IS NULL OR due_date >= assigned_on", name="due_after_assigned"),)
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(20), default="homework", index=True)
    title: Mapped[str] = mapped_column(String(200))
    details: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(2), default="en")  # en|ur (Urdu prints right-to-left)
    assigned_on: Mapped[date] = mapped_column(Date, index=True)
    due_date: Mapped[date | None] = mapped_column(Date)  # also the end of a plan / holiday period
    requires_submission: Mapped[bool] = mapped_column(Boolean, default=False)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    attachments: Mapped[list[HomeworkAttachment]] = relationship(
        cascade="all, delete-orphan", order_by="HomeworkAttachment.id", lazy="selectin")


class HomeworkAttachment(IdMixin, TimestampMixin, Base):
    __tablename__ = "homework_attachments"
    homework_id: Mapped[int] = mapped_column(ForeignKey("homework.id", ondelete="CASCADE"), index=True)
    file_path: Mapped[str] = mapped_column(String(300))
    original_name: Mapped[str] = mapped_column(String(200))
    mime_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(Integer)


class HomeworkSubmission(IdMixin, TimestampMixin, Base):
    __tablename__ = "homework_submissions"
    __table_args__ = (UniqueConstraint("homework_id", "student_id"),)
    homework_id: Mapped[int] = mapped_column(ForeignKey("homework.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(15))
    checked_on: Mapped[date | None] = mapped_column(Date)
    feedback: Mapped[str | None] = mapped_column(String(500))
    marked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
