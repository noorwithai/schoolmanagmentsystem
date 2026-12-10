"""Examinations: exam types, grading scales, exams with papers (date sheet), marks,
and compiled results (frozen snapshot used for report cards, positions and analysis)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import CampusMixin, IdMixin, TimestampMixin

Marks = Numeric(6, 2)
Pct = Numeric(5, 2)

EXAM_STATUSES = ("open", "compiled", "approved", "published")

DEFAULT_EXAM_TYPES = (
    ("WEEKLY", "Weekly test", "ہفتہ وار ٹیسٹ"),
    ("MONTHLY", "Monthly test", "ماہانہ ٹیسٹ"),
    ("FIRST_TERM", "First term examination", "پہلا ٹرم امتحان"),
    ("MIDTERM", "Midterm examination", "وسط مدتی امتحان"),
    ("FINAL_TERM", "Final term examination", "آخری ٹرم امتحان"),
    ("ANNUAL", "Annual examination", "سالانہ امتحان"),
)

# min %, grade, GPA, remark, fail?
DEFAULT_GRADE_BANDS = (
    (80, "A1", Decimal("4.00"), "Outstanding", False),
    (70, "A", Decimal("3.50"), "Excellent", False),
    (60, "B", Decimal("3.00"), "Very good", False),
    (50, "C", Decimal("2.50"), "Good", False),
    (40, "D", Decimal("2.00"), "Satisfactory", False),
    (33, "E", Decimal("1.00"), "Needs improvement", False),
    (0, "F", Decimal("0.00"), "Fail", True),
)


class ExamType(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "exam_types"
    __table_args__ = (UniqueConstraint("campus_id", "code"),)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(80))
    name_ur: Mapped[str | None] = mapped_column(String(80))
    display_order: Mapped[int] = mapped_column(Integer, default=0)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class GradingScale(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "grading_scales"
    __table_args__ = (UniqueConstraint("campus_id", "name"),)
    name: Mapped[str] = mapped_column(String(80))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    bands: Mapped[list[GradeBand]] = relationship(
        back_populates="scale", order_by="GradeBand.min_percent.desc()", lazy="selectin",
        cascade="all, delete-orphan")


class GradeBand(IdMixin, Base):
    __tablename__ = "grade_bands"
    __table_args__ = (
        UniqueConstraint("scale_id", "grade"),
        UniqueConstraint("scale_id", "min_percent"),
        CheckConstraint("min_percent >= 0 AND min_percent <= 100", name="min_range"),
        CheckConstraint("gpa IS NULL OR (gpa >= 0 AND gpa <= 5)", name="gpa_range"),
    )
    scale_id: Mapped[int] = mapped_column(ForeignKey("grading_scales.id", ondelete="CASCADE"), index=True)
    min_percent: Mapped[Decimal] = mapped_column(Pct)
    grade: Mapped[str] = mapped_column(String(5))
    gpa: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    remark: Mapped[str | None] = mapped_column(String(80))
    is_fail: Mapped[bool] = mapped_column(Boolean, default=False)

    scale: Mapped[GradingScale] = relationship(back_populates="bands")


class Exam(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "exams"
    __table_args__ = (
        UniqueConstraint("campus_id", "session_id", "name"),
        CheckConstraint("end_date >= start_date", name="dates_ordered"),
        CheckConstraint("pass_percent >= 0 AND pass_percent <= 100", name="pass_range"),
        CheckConstraint("max_grace_marks >= 0", name="grace_nonneg"),
    )
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    exam_type_id: Mapped[int] = mapped_column(ForeignKey("exam_types.id"), index=True)
    grading_scale_id: Mapped[int] = mapped_column(ForeignKey("grading_scales.id"))
    name: Mapped[str] = mapped_column(String(150))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    # attendance shown on the report card is counted from this date (default: session start)
    attendance_from: Mapped[date | None] = mapped_column(Date)
    pass_percent: Mapped[Decimal] = mapped_column(Pct, default=Decimal("33"))
    max_grace_marks: Mapped[Decimal] = mapped_column(Marks, default=Decimal("5"))
    rank_failed: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)
    notes: Mapped[str | None] = mapped_column(String(300))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    compiled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    compiled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    exam_type: Mapped[ExamType] = relationship(lazy="selectin")
    papers: Mapped[list[ExamPaper]] = relationship(
        back_populates="exam", lazy="selectin", cascade="all, delete-orphan",
        order_by="[ExamPaper.class_id, ExamPaper.paper_date, ExamPaper.id]")


class ExamPaper(IdMixin, TimestampMixin, Base):
    """One subject of one class in an exam: the date sheet row and its marks scheme."""

    __tablename__ = "exam_papers"
    __table_args__ = (
        UniqueConstraint("exam_id", "class_id", "subject_id"),
        CheckConstraint("theory_max >= 0 AND practical_max >= 0 AND oral_max >= 0", name="max_nonneg"),
        CheckConstraint("theory_max + practical_max + oral_max > 0", name="max_positive"),
        CheckConstraint("pass_marks >= 0 AND pass_marks <= theory_max + practical_max + oral_max",
                        name="pass_range"),
    )
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True)
    paper_date: Mapped[date | None] = mapped_column(Date)
    start_time: Mapped[str | None] = mapped_column(String(5))
    end_time: Mapped[str | None] = mapped_column(String(5))
    venue: Mapped[str | None] = mapped_column(String(60))
    theory_max: Mapped[Decimal] = mapped_column(Marks, default=Decimal("100"))
    practical_max: Mapped[Decimal] = mapped_column(Marks, default=Decimal("0"))
    oral_max: Mapped[Decimal] = mapped_column(Marks, default=Decimal("0"))
    pass_marks: Mapped[Decimal] = mapped_column(Marks, default=Decimal("33"))

    exam: Mapped[Exam] = relationship(back_populates="papers")

    @property
    def total_max(self) -> Decimal:
        return self.theory_max + self.practical_max + self.oral_max


class ExamMark(IdMixin, TimestampMixin, Base):
    __tablename__ = "exam_marks"
    __table_args__ = (
        UniqueConstraint("paper_id", "student_id"),
        CheckConstraint("(theory IS NULL OR theory >= 0) AND (practical IS NULL OR practical >= 0) "
                        "AND (oral IS NULL OR oral >= 0)", name="marks_nonneg"),
        CheckConstraint("grace >= 0", name="grace_nonneg"),
    )
    paper_id: Mapped[int] = mapped_column(ForeignKey("exam_papers.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    theory: Mapped[Decimal | None] = mapped_column(Marks)
    practical: Mapped[Decimal | None] = mapped_column(Marks)
    oral: Mapped[Decimal | None] = mapped_column(Marks)
    is_absent: Mapped[bool] = mapped_column(Boolean, default=False)
    grace: Mapped[Decimal] = mapped_column(Marks, default=Decimal("0"))
    grace_reason: Mapped[str | None] = mapped_column(String(200))
    grace_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    remarks: Mapped[str | None] = mapped_column(String(100))
    entered_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    @property
    def raw(self) -> Decimal:
        if self.is_absent:
            return Decimal("0")
        return (self.theory or 0) + (self.practical or 0) + (self.oral or 0)

    @property
    def obtained(self) -> Decimal:
        return Decimal("0") if self.is_absent else self.raw + (self.grace or 0)


class ExamResult(IdMixin, TimestampMixin, Base):
    """Compiled result of one student in one exam (frozen when the exam is compiled)."""

    __tablename__ = "exam_results"
    __table_args__ = (UniqueConstraint("exam_id", "student_id"),)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id"), index=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id"), index=True)
    roll_no: Mapped[int | None] = mapped_column(Integer)
    total_max: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    total_obtained: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    percentage: Mapped[Decimal] = mapped_column(Pct)
    grade: Mapped[str] = mapped_column(String(5))
    gpa: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    result: Mapped[str] = mapped_column(String(10))  # pass | fail
    failed_subjects: Mapped[int] = mapped_column(Integer, default=0)
    section_position: Mapped[int | None] = mapped_column(Integer)
    class_position: Mapped[int | None] = mapped_column(Integer)
    attendance_attended: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    attendance_working: Mapped[int | None] = mapped_column(Integer)
    teacher_remarks: Mapped[str | None] = mapped_column(String(300))
    principal_remarks: Mapped[str | None] = mapped_column(String(300))
    verification_code: Mapped[str] = mapped_column(String(16), unique=True)

    subjects: Mapped[list[ExamResultSubject]] = relationship(
        back_populates="result", lazy="selectin", cascade="all, delete-orphan",
        order_by="ExamResultSubject.id")


class ExamResultSubject(IdMixin, Base):
    __tablename__ = "exam_result_subjects"
    __table_args__ = (UniqueConstraint("result_id", "paper_id"),)
    result_id: Mapped[int] = mapped_column(ForeignKey("exam_results.id", ondelete="CASCADE"), index=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("exam_papers.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    max_marks: Mapped[Decimal] = mapped_column(Marks)
    theory: Mapped[Decimal | None] = mapped_column(Marks)
    practical: Mapped[Decimal | None] = mapped_column(Marks)
    oral: Mapped[Decimal | None] = mapped_column(Marks)
    grace: Mapped[Decimal] = mapped_column(Marks, default=Decimal("0"))
    obtained: Mapped[Decimal] = mapped_column(Marks)
    percentage: Mapped[Decimal] = mapped_column(Pct)
    grade: Mapped[str] = mapped_column(String(5))
    gpa: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    passed: Mapped[bool] = mapped_column(Boolean)
    is_absent: Mapped[bool] = mapped_column(Boolean, default=False)
    subject_position: Mapped[int | None] = mapped_column(Integer)
    remarks: Mapped[str | None] = mapped_column(String(100))

    result: Mapped[ExamResult] = relationship(back_populates="subjects")
