"""Certificate wording templates and the register of issued documents (serial numbers,
QR verification codes, revocation)."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import CampusMixin, IdMixin, TimestampMixin

# certificates with editable wording; ID cards are layouts without wording
CERTIFICATE_TYPES = ("slc", "character", "bonafide", "experience")
DOC_TYPES = (*CERTIFICATE_TYPES, "student_id_card", "employee_id_card")
SERIAL_PREFIX = {"slc": "SLC", "character": "CHR", "bonafide": "BON", "experience": "EXP",
                 "student_id_card": "SID", "employee_id_card": "EID"}
DOC_TITLES = {"slc": "School Leaving Certificate", "character": "Character Certificate",
              "bonafide": "Bonafide Certificate", "experience": "Experience Certificate",
              "student_id_card": "Student ID Card", "employee_id_card": "Employee ID Card"}


class DocumentTemplate(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "document_templates"
    __table_args__ = (UniqueConstraint("campus_id", "doc_type"),)
    doc_type: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(150))
    body: Mapped[str] = mapped_column(Text)
    orientation: Mapped[str] = mapped_column(String(10), default="portrait")  # portrait|landscape
    margin_mm: Mapped[int] = mapped_column(Integer, default=18)
    show_qr: Mapped[bool] = mapped_column(Boolean, default=True)
    show_stamp: Mapped[bool] = mapped_column(Boolean, default=True)
    show_signature: Mapped[bool] = mapped_column(Boolean, default=True)


class IssuedDocument(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "issued_documents"
    __table_args__ = (UniqueConstraint("campus_id", "serial_no"),)
    doc_type: Mapped[str] = mapped_column(String(30), index=True)
    serial_no: Mapped[str] = mapped_column(String(30))
    subject_type: Mapped[str] = mapped_column(String(10))  # student | employee
    subject_id: Mapped[int] = mapped_column(Integer, index=True)
    title: Mapped[str] = mapped_column(String(150))
    issued_on: Mapped[date] = mapped_column(Date)
    verification_code: Mapped[str] = mapped_column(String(16), unique=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # frozen wording + facts at issue time
    status: Mapped[str] = mapped_column(String(10), default="issued", index=True)  # issued|revoked
    print_count: Mapped[int] = mapped_column(Integer, default=0)
    revoked_reason: Mapped[str | None] = mapped_column(String(200))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    issued_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
