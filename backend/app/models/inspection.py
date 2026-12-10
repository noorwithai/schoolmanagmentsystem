"""School inspection & performance monitoring: checklists (daily / weekly / monthly) scored
for a classroom or a teacher, and per-student observations (notebooks, homework, uniform,
discipline, progress) that also fill the printable monitoring sheets."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import CampusMixin, IdMixin, TimestampMixin

FREQUENCIES = ("daily", "weekly", "monthly")
ITEM_KINDS = ("rating", "yes_no", "percent")
OBSERVATION_CATEGORIES = ("notebook", "homework", "uniform", "discipline", "cleanliness", "progress")
OBSERVATION_RATINGS = ("good", "fair", "poor", "absent")
CATEGORY_LABELS = {"notebook": "Notebook checking", "homework": "Homework checking", "uniform": "Uniform",
                   "discipline": "Discipline", "cleanliness": "Cleanliness", "progress": "Individual progress"}

# template name, frequency, items: (label, category, kind, max)
DEFAULT_TEMPLATES = (
    ("Daily classroom inspection", "daily", (
        ("Teacher present and on time", "punctuality", "yes_no", 1),
        ("Lesson plan / diary prepared", "lesson_planning", "yes_no", 1),
        ("Classroom cleanliness", "cleanliness", "rating", 5),
        ("Student discipline", "discipline", "rating", 5),
        ("Uniform of students", "uniform", "rating", 5),
        ("Homework checked", "homework", "rating", 5),
        ("Student notebooks checked", "notebooks", "rating", 5),
    )),
    ("Weekly inspection", "weekly", (
        ("Teacher punctuality during the week", "punctuality", "rating", 5),
        ("Lesson planning", "lesson_planning", "rating", 5),
        ("Teaching quality (lesson observed)", "teaching", "rating", 5),
        ("Homework given and checked", "homework", "rating", 5),
        ("Notebook checking", "notebooks", "rating", 5),
        ("Classroom cleanliness", "cleanliness", "rating", 5),
        ("Student discipline", "discipline", "rating", 5),
        ("Uniform", "uniform", "rating", 5),
    )),
    ("Monthly inspection", "monthly", (
        ("Syllabus completed as planned (%)", "syllabus", "percent", 100),
        ("Lesson plans maintained", "lesson_planning", "rating", 5),
        ("Teaching quality", "teaching", "rating", 5),
        ("Assessment and feedback to students", "homework", "rating", 5),
        ("Notebook checking", "notebooks", "rating", 5),
        ("Weak students supported", "progress", "rating", 5),
        ("Classroom environment and displays", "cleanliness", "rating", 5),
        ("Record keeping (attendance, diary, registers)", "records", "rating", 5),
    )),
)


class InspectionTemplate(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "inspection_templates"
    __table_args__ = (UniqueConstraint("campus_id", "name"),)
    name: Mapped[str] = mapped_column(String(100))
    frequency: Mapped[str] = mapped_column(String(10), default="daily")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    items: Mapped[list[InspectionItem]] = relationship(
        cascade="all, delete-orphan", order_by="InspectionItem.seq", lazy="selectin")


class InspectionItem(IdMixin, TimestampMixin, Base):
    __tablename__ = "inspection_items"
    __table_args__ = (UniqueConstraint("template_id", "seq"),
                      CheckConstraint("max_score > 0", name="max_positive"))
    template_id: Mapped[int] = mapped_column(ForeignKey("inspection_templates.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(150))
    category: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(10), default="rating")
    max_score: Mapped[int] = mapped_column(Integer, default=5)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Inspection(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "inspections"
    __table_args__ = (CheckConstraint("percent IS NULL OR (percent >= 0 AND percent <= 100)", name="percent_range"),
                      CheckConstraint("section_id IS NOT NULL OR employee_id IS NOT NULL", name="has_subject"))
    template_id: Mapped[int] = mapped_column(ForeignKey("inspection_templates.id", ondelete="RESTRICT"), index=True)
    inspection_date: Mapped[date] = mapped_column(Date, index=True)
    section_id: Mapped[int | None] = mapped_column(ForeignKey("sections.id", ondelete="SET NULL"), index=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="SET NULL"))
    inspector_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    remarks: Mapped[str | None] = mapped_column(Text)

    scores: Mapped[list[InspectionScore]] = relationship(
        cascade="all, delete-orphan", order_by="InspectionScore.item_id", lazy="selectin")


class InspectionScore(IdMixin, Base):
    __tablename__ = "inspection_scores"
    __table_args__ = (UniqueConstraint("inspection_id", "item_id"),
                      CheckConstraint("score IS NULL OR score >= 0", name="score_nonneg"))
    inspection_id: Mapped[int] = mapped_column(ForeignKey("inspections.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("inspection_items.id", ondelete="RESTRICT"))
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))  # None = not applicable
    remark: Mapped[str | None] = mapped_column(String(200))


class StudentObservation(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "student_observations"
    __table_args__ = (UniqueConstraint("student_id", "obs_date", "category"),)
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    obs_date: Mapped[date] = mapped_column(Date, index=True)
    category: Mapped[str] = mapped_column(String(20))
    rating: Mapped[str] = mapped_column(String(10))
    remark: Mapped[str | None] = mapped_column(String(200))
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
