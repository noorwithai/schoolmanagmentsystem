"""Library: catalogue (books and their physical copies), loans to students and staff, and
fines for late, lost or damaged books.

A copy can be on only one open loan at a time (partial unique index). Fines collected at the
library desk are posted to accounts exactly once (source ``library_fine``)."""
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
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import ZERO, CampusMixin, IdMixin, Money, TimestampMixin

COPY_STATUSES = ("available", "issued", "lost", "damaged", "withdrawn")
COPY_CONDITIONS = ("new", "good", "fair", "poor")
BORROWER_TYPES = ("student", "employee")
LOAN_STATUSES = ("issued", "returned", "lost")
FINE_KINDS = ("late", "lost", "damaged")
FINE_STATUSES = ("unpaid", "paid", "waived")

DEFAULT_LIBRARY_CATEGORIES = ("Textbooks", "Reference", "Fiction", "Islamic studies", "Urdu literature",
                              "Science", "History & geography", "Children's books", "Magazines")
# setting key, default
DEFAULT_LIBRARY_SETTINGS = {
    "loan_days_student": 14, "loan_days_employee": 30,
    "max_books_student": 2, "max_books_employee": 5,
    "max_renewals": 1, "fine_per_day": "5.00", "max_fine": "200.00", "grace_days": 0,
    "block_when_overdue": True, "block_unpaid_fines": True,
}


class BookCategory(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "library_categories"
    __table_args__ = (UniqueConstraint("campus_id", "name"),)
    name: Mapped[str] = mapped_column(String(80))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Book(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "library_books"
    __table_args__ = (
        Index("uq_library_books_isbn", "campus_id", "isbn", unique=True,
              postgresql_where=text("isbn IS NOT NULL"), sqlite_where=text("isbn IS NOT NULL")),
        CheckConstraint("price IS NULL OR price >= 0", name="price_nonneg"),
    )
    title: Mapped[str] = mapped_column(String(250), index=True)
    author: Mapped[str | None] = mapped_column(String(200), index=True)
    publisher: Mapped[str | None] = mapped_column(String(150))
    isbn: Mapped[str | None] = mapped_column(String(13))  # digits (and a final X for ISBN-10)
    edition: Mapped[str | None] = mapped_column(String(40))
    publish_year: Mapped[int | None] = mapped_column(Integer)
    language: Mapped[str] = mapped_column(String(20), default="English")
    category_id: Mapped[int | None] = mapped_column(ForeignKey("library_categories.id", ondelete="SET NULL"),
                                                    index=True)
    shelf: Mapped[str | None] = mapped_column(String(40))
    price: Mapped[Decimal | None] = mapped_column(Money)
    notes: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    copies: Mapped[list[BookCopy]] = relationship(back_populates="book", order_by="BookCopy.id",
                                                  cascade="all, delete-orphan")


class BookCopy(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "library_copies"
    __table_args__ = (UniqueConstraint("campus_id", "accession_no"),)
    book_id: Mapped[int] = mapped_column(ForeignKey("library_books.id", ondelete="CASCADE"), index=True)
    accession_no: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(12), default="available", index=True)
    condition: Mapped[str] = mapped_column(String(10), default="good")
    acquired_on: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(12), default="purchase")  # purchase | donation
    remarks: Mapped[str | None] = mapped_column(String(300))

    book: Mapped[Book] = relationship(back_populates="copies")


class LibraryLoan(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "library_loans"
    __table_args__ = (
        CheckConstraint("(student_id IS NULL) <> (employee_id IS NULL)", name="one_borrower"),
        CheckConstraint("due_date >= issued_on", name="due_after_issue"),
        CheckConstraint("returned_on IS NULL OR returned_on >= issued_on", name="return_after_issue"),
        Index("uq_library_loans_open_copy", "copy_id", unique=True,
              postgresql_where=text("status = 'issued'"), sqlite_where=text("status = 'issued'")),
    )
    copy_id: Mapped[int] = mapped_column(ForeignKey("library_copies.id", ondelete="RESTRICT"), index=True)
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id", ondelete="RESTRICT"), index=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"), index=True)
    issued_on: Mapped[date] = mapped_column(Date, index=True)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    returned_on: Mapped[date | None] = mapped_column(Date)
    renewals: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(10), default="issued", index=True)
    return_condition: Mapped[str | None] = mapped_column(String(10))
    remarks: Mapped[str | None] = mapped_column(String(300))
    issued_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    returned_to_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_reminder_on: Mapped[date | None] = mapped_column(Date)

    copy: Mapped[BookCopy] = relationship()


class LibraryFine(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "library_fines"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        UniqueConstraint("loan_id", "kind"),
    )
    fine_no: Mapped[str] = mapped_column(String(30))
    loan_id: Mapped[int] = mapped_column(ForeignKey("library_loans.id", ondelete="RESTRICT"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    days: Mapped[int] = mapped_column(Integer, default=0)
    amount: Mapped[Decimal] = mapped_column(Money, default=ZERO)
    status: Mapped[str] = mapped_column(String(10), default="unpaid", index=True)
    paid_on: Mapped[date | None] = mapped_column(Date)
    method: Mapped[str | None] = mapped_column(String(20))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("finance_accounts.id", ondelete="RESTRICT"))
    waived_reason: Mapped[str | None] = mapped_column(String(200))
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(Text)

    loan: Mapped[LibraryLoan] = relationship()
