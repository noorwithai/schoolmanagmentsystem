"""Classes, sections, subjects, employees, students, guardians, enrollments."""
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
from app.models.base import CampusMixin, IdMixin, Money, SoftDeleteMixin, TimestampMixin


class SchoolClass(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "classes"
    __table_args__ = (UniqueConstraint("campus_id", "name"),)
    name: Mapped[str] = mapped_column(String(50))
    name_ur: Mapped[str | None] = mapped_column(String(50))
    display_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    sections: Mapped[list[Section]] = relationship(
        back_populates="school_class", order_by="Section.name", lazy="selectin"
    )


class Section(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "sections"
    __table_args__ = (
        UniqueConstraint("class_id", "name"),
        CheckConstraint("capacity > 0", name="capacity_positive"),
    )
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(20))
    capacity: Mapped[int] = mapped_column(Integer, default=40)
    room: Mapped[str | None] = mapped_column(String(30))
    class_teacher_id: Mapped[int | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    school_class: Mapped[SchoolClass] = relationship(back_populates="sections", lazy="joined")

    @property
    def label(self) -> str:
        return f"{self.school_class.name} - {self.name}"


class Subject(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "subjects"
    __table_args__ = (UniqueConstraint("campus_id", "code"),)
    name: Mapped[str] = mapped_column(String(80))
    name_ur: Mapped[str | None] = mapped_column(String(80))
    code: Mapped[str] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ClassSubject(IdMixin, Base):
    __tablename__ = "class_subjects"
    __table_args__ = (UniqueConstraint("class_id", "subject_id"),)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="RESTRICT"), index=True)
    is_optional: Mapped[bool] = mapped_column(Boolean, default=False)


class Employee(IdMixin, TimestampMixin, SoftDeleteMixin, CampusMixin, Base):
    __tablename__ = "employees"
    __table_args__ = (UniqueConstraint("campus_id", "employee_no"),)
    employee_no: Mapped[str] = mapped_column(String(30))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), unique=True)
    full_name: Mapped[str] = mapped_column(String(150), index=True)
    father_name: Mapped[str | None] = mapped_column(String(150))
    cnic: Mapped[str | None] = mapped_column(String(20))
    gender: Mapped[str] = mapped_column(String(10))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(120))
    address: Mapped[str | None] = mapped_column(String(300))
    designation: Mapped[str] = mapped_column(String(80))
    department: Mapped[str | None] = mapped_column(String(80))
    employee_type: Mapped[str] = mapped_column(String(20), default="teaching")  # teaching|non_teaching
    qualification: Mapped[str | None] = mapped_column(String(200))
    experience_years: Mapped[int] = mapped_column(Integer, default=0)
    joining_date: Mapped[date] = mapped_column(Date)
    basic_salary: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|resigned|terminated
    leaving_date: Mapped[date | None] = mapped_column(Date)
    photo_path: Mapped[str | None] = mapped_column(String(300))


class TeacherAssignment(IdMixin, TimestampMixin, Base):
    """Which teacher teaches which subject (or is class teacher) in a section.

    Used for row-level access: teachers only see their assigned sections.
    """

    __tablename__ = "teacher_assignments"
    __table_args__ = (UniqueConstraint("session_id", "section_id", "subject_id", "employee_id"),)
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"))


class FeeCategory(IdMixin, TimestampMixin, CampusMixin, Base):
    """Student fee category (Regular, Staff child, Scholarship ...)."""

    __tablename__ = "fee_categories"
    __table_args__ = (UniqueConstraint("campus_id", "name"),)
    name: Mapped[str] = mapped_column(String(60))
    discount_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))
    description: Mapped[str | None] = mapped_column(String(200))


class Guardian(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "guardians"
    full_name: Mapped[str] = mapped_column(String(150), index=True)
    cnic: Mapped[str | None] = mapped_column(String(20), index=True)
    phone: Mapped[str] = mapped_column(String(30), index=True)
    whatsapp: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(120))
    occupation: Mapped[str | None] = mapped_column(String(100))
    address: Mapped[str | None] = mapped_column(String(300))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), unique=True)
    whatsapp_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    sms_consent: Mapped[bool] = mapped_column(Boolean, default=True)


class Student(IdMixin, TimestampMixin, SoftDeleteMixin, CampusMixin, Base):
    __tablename__ = "students"
    __table_args__ = (
        UniqueConstraint("campus_id", "admission_no"),
        UniqueConstraint("campus_id", "gr_no"),
        CheckConstraint("discount_percent >= 0 AND discount_percent <= 100", name="discount_range"),
    )
    admission_no: Mapped[str] = mapped_column(String(30))
    gr_no: Mapped[str] = mapped_column(String(30))
    first_name: Mapped[str] = mapped_column(String(80), index=True)
    last_name: Mapped[str | None] = mapped_column(String(80))
    father_name: Mapped[str] = mapped_column(String(150), index=True)
    mother_name: Mapped[str | None] = mapped_column(String(150))
    b_form_no: Mapped[str | None] = mapped_column(String(20), index=True)
    date_of_birth: Mapped[date] = mapped_column(Date)
    gender: Mapped[str] = mapped_column(String(10))
    blood_group: Mapped[str | None] = mapped_column(String(5))
    religion: Mapped[str | None] = mapped_column(String(30))
    nationality: Mapped[str] = mapped_column(String(40), default="Pakistani")
    address: Mapped[str | None] = mapped_column(String(300))
    city: Mapped[str | None] = mapped_column(String(60))
    parent_phone: Mapped[str | None] = mapped_column(String(30))
    parent_whatsapp: Mapped[str | None] = mapped_column(String(30))
    emergency_contact_name: Mapped[str | None] = mapped_column(String(150))
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(30))
    admission_date: Mapped[date] = mapped_column(Date)
    previous_school: Mapped[str | None] = mapped_column(String(200))
    medical_info: Mapped[str | None] = mapped_column(Text)
    photo_path: Mapped[str | None] = mapped_column(String(300))
    fee_category_id: Mapped[int | None] = mapped_column(ForeignKey("fee_categories.id", ondelete="SET NULL"))
    discount_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))
    scholarship_note: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    # active | withdrawn | graduated | transferred_out | alumni
    leaving_date: Mapped[date | None] = mapped_column(Date)
    leaving_reason: Mapped[str | None] = mapped_column(String(300))
    slc_no: Mapped[str | None] = mapped_column(String(30))

    enrollments: Mapped[list[Enrollment]] = relationship(
        back_populates="student", order_by="Enrollment.id", lazy="selectin"
    )
    guardian_links: Mapped[list[StudentGuardian]] = relationship(
        back_populates="student", lazy="selectin", cascade="all, delete-orphan"
    )

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name or ''}".strip()


class StudentGuardian(IdMixin, Base):
    __tablename__ = "student_guardians"
    __table_args__ = (UniqueConstraint("student_id", "guardian_id"),)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    guardian_id: Mapped[int] = mapped_column(ForeignKey("guardians.id", ondelete="RESTRICT"), index=True)
    relation: Mapped[str] = mapped_column(String(30), default="Father")
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)

    student: Mapped[Student] = relationship(back_populates="guardian_links")
    guardian: Mapped[Guardian] = relationship(lazy="joined")


class Enrollment(IdMixin, TimestampMixin, Base):
    """A student's placement in a section for an academic session (history kept)."""

    __tablename__ = "enrollments"
    __table_args__ = (
        UniqueConstraint("student_id", "session_id", "section_id"),
    )
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("academic_sessions.id"), index=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id"), index=True)
    roll_no: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    # active | promoted | transferred | withdrawn | completed
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    remarks: Mapped[str | None] = mapped_column(String(200))

    student: Mapped[Student] = relationship(back_populates="enrollments")
    section: Mapped[Section] = relationship(lazy="joined")


class StudentDocument(IdMixin, TimestampMixin, Base):
    __tablename__ = "student_documents"
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[str] = mapped_column(String(40))
    file_path: Mapped[str] = mapped_column(String(300))
    original_name: Mapped[str] = mapped_column(String(200))
    mime_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(Integer)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
