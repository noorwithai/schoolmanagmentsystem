"""Library: catalogue (titles and numbered copies), circulation desk (issue, return, renew,
lost), fines with payment to accounts or waiver, overdue reminders, settings and exports."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_, select

from app.api.deps import Ctx, require
from app.models import Employee, Section, Student
from app.models.library import (
    COPY_CONDITIONS,
    Book,
    BookCategory,
    BookCopy,
    LibraryFine,
    LibraryLoan,
)
from app.services import export
from app.services import library as svc
from app.services.common import apply_changes, audit_ctx, paginate
from app.services.fees import q as money_q
from app.services.pdf import _profile
from app.services.students import active_enrollment

router = APIRouter(prefix="/library", tags=["library"])
ACCESSION = r"^[A-Za-z0-9][A-Za-z0-9\-/]{0,29}$"
METHODS = ("cash", "bank", "easypaisa", "jazzcash", "cheque", "online")


def _s(v) -> str | None:
    return None if v is None else str(v)


def _isbn(v: str | None) -> str | None:
    if not v:
        return None
    s = re.sub(r"[\s-]", "", v).upper()
    if len(s) == 13 and s.isdigit():
        if sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(s)) % 10 == 0:
            return s
    elif len(s) == 10 and s[:9].isdigit() and (s[9].isdigit() or s[9] == "X"):
        if sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(s)) % 11 == 0:
            return s
    raise ValueError("Not a valid ISBN-10 or ISBN-13 (check the digits)")


# ---------------------------------------------------------------- summary & settings
@router.get("/summary")
def summary(ctx: Ctx = Depends(require("library.view"))):
    cid, today = ctx.campus_id, date.today()
    copies = dict(ctx.db.execute(select(BookCopy.status, func.count()).where(BookCopy.campus_id == cid)
                                 .group_by(BookCopy.status)).all())
    titles = ctx.db.scalar(select(func.count()).select_from(Book).where(Book.campus_id == cid, Book.is_active.is_(True)))
    overdue = ctx.db.scalar(select(func.count()).select_from(LibraryLoan).where(
        LibraryLoan.campus_id == cid, LibraryLoan.status == "issued", LibraryLoan.due_date < today))
    due_today = ctx.db.scalar(select(func.count()).select_from(LibraryLoan).where(
        LibraryLoan.campus_id == cid, LibraryLoan.status == "issued", LibraryLoan.due_date == today))
    unpaid = ctx.db.scalar(select(func.coalesce(func.sum(LibraryFine.amount), 0)).where(
        LibraryFine.campus_id == cid, LibraryFine.status == "unpaid"))
    issued_today = ctx.db.scalar(select(func.count()).select_from(LibraryLoan).where(
        LibraryLoan.campus_id == cid, LibraryLoan.issued_on == today))
    return {"titles": titles or 0, "copies": sum(copies.values()), "copies_by_status": copies,
            "issued": copies.get("issued", 0), "overdue": overdue or 0, "due_today": due_today or 0,
            "issued_today": issued_today or 0, "unpaid_fines": str(money_q(unpaid or 0))}


class SettingsIn(BaseModel):
    loan_days_student: int = Field(ge=1, le=180)
    loan_days_employee: int = Field(ge=1, le=365)
    max_books_student: int = Field(ge=1, le=20)
    max_books_employee: int = Field(ge=1, le=50)
    max_renewals: int = Field(ge=0, le=10)
    fine_per_day: Decimal = Field(ge=0, le=10000)
    max_fine: Decimal = Field(ge=0, le=1000000)
    grace_days: int = Field(ge=0, le=30)
    block_when_overdue: bool = True
    block_unpaid_fines: bool = True


@router.get("/settings")
def get_settings_(ctx: Ctx = Depends(require("library.view"))):
    return svc.settings(ctx.db, ctx.campus_id)


@router.put("/settings")
def put_settings(body: SettingsIn, ctx: Ctx = Depends(require("library.approve"))):
    before = svc.settings(ctx.db, ctx.campus_id)
    after = svc.save_settings(ctx.db, ctx.campus_id, body.model_dump())
    audit_ctx(ctx, "update", "library_settings", None, "Changed library rules",
              {k: [before[k], after[k]] for k in after if str(before.get(k)) != str(after[k])})
    ctx.db.commit()
    return after


# ---------------------------------------------------------------- categories
class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    is_active: bool = True


@router.get("/categories")
def list_categories(ctx: Ctx = Depends(require("library.view"))):
    svc.ensure_defaults(ctx.db, ctx.campus_id)
    counts = dict(ctx.db.execute(select(Book.category_id, func.count()).where(Book.campus_id == ctx.campus_id)
                                 .group_by(Book.category_id)).all())
    rows = ctx.db.scalars(select(BookCategory).where(BookCategory.campus_id == ctx.campus_id).order_by(BookCategory.name))
    ctx.db.commit()
    return [{"id": c.id, "name": c.name, "is_active": c.is_active, "books": counts.get(c.id, 0)} for c in rows]


def _category(ctx: Ctx, cat_id: int) -> BookCategory:
    c = ctx.db.get(BookCategory, cat_id)
    if c is None or c.campus_id != ctx.campus_id:
        raise HTTPException(404, "Category not found")
    return c


def _unique_category(ctx: Ctx, name: str, exclude: int | None = None) -> None:
    hit = ctx.db.scalar(select(BookCategory.id).where(BookCategory.campus_id == ctx.campus_id,
                                                      func.lower(BookCategory.name) == name.lower()))
    if hit and hit != exclude:
        raise HTTPException(409, f"A category named '{name}' already exists")


@router.post("/categories", status_code=201)
def create_category(body: CategoryIn, ctx: Ctx = Depends(require("library.edit"))):
    name = body.name.strip()
    _unique_category(ctx, name)
    c = BookCategory(campus_id=ctx.campus_id, name=name, is_active=body.is_active)
    ctx.db.add(c)
    ctx.db.flush()
    audit_ctx(ctx, "create", "library_category", c.id, f"Library category {name}")
    ctx.db.commit()
    return {"id": c.id}


@router.put("/categories/{cat_id}")
def update_category(cat_id: int, body: CategoryIn, ctx: Ctx = Depends(require("library.edit"))):
    c = _category(ctx, cat_id)
    _unique_category(ctx, body.name.strip(), c.id)
    diff = apply_changes(c, {"name": body.name.strip(), "is_active": body.is_active})
    audit_ctx(ctx, "update", "library_category", c.id, f"Library category {c.name}", diff)
    ctx.db.commit()
    return {"id": c.id}


# ---------------------------------------------------------------- books & copies
class BookIn(BaseModel):
    title: str = Field(min_length=1, max_length=250)
    author: str | None = Field(default=None, max_length=200)
    publisher: str | None = Field(default=None, max_length=150)
    isbn: str | None = None
    edition: str | None = Field(default=None, max_length=40)
    publish_year: int | None = Field(default=None, ge=1500, le=2100)
    language: str = Field(default="English", max_length=20)
    category_id: int | None = None
    shelf: str | None = Field(default=None, max_length=40)
    price: Decimal | None = Field(default=None, ge=0, le=10_000_000)
    notes: str | None = Field(default=None, max_length=500)
    is_active: bool = True

    @field_validator("isbn")
    @classmethod
    def _check_isbn(cls, v: str | None) -> str | None:
        return _isbn(v)


class CopiesIn(BaseModel):
    count: int = Field(default=1, ge=0, le=200)
    accession_nos: list[str] = Field(default_factory=list, max_length=200)
    condition: str = "new"
    acquired_on: date | None = None
    source: str = Field(default="purchase", pattern=r"^(purchase|donation)$")

    @model_validator(mode="after")
    def _check(self):
        if self.condition not in COPY_CONDITIONS:
            raise ValueError("Unknown condition")
        self.accession_nos = [a.strip() for a in self.accession_nos if a.strip()]
        for a in self.accession_nos:
            if not re.match(ACCESSION, a):
                raise ValueError(f"Accession number '{a}' may use only letters, digits, - and /")
        if len(set(a.lower() for a in self.accession_nos)) != len(self.accession_nos):
            raise ValueError("The same accession number is listed twice")
        if self.accession_nos:
            self.count = len(self.accession_nos)
        return self


class NewBookIn(BookIn):
    copies: CopiesIn = Field(default_factory=CopiesIn)


def _book(ctx: Ctx, book_id: int) -> Book:
    b = ctx.db.get(Book, book_id)
    if b is None or b.campus_id != ctx.campus_id:
        raise HTTPException(404, "Book not found")
    return b


def _check_book(ctx: Ctx, body: BookIn, exclude: int | None = None) -> None:
    if body.category_id:
        _category(ctx, body.category_id)
    if body.isbn:
        hit = ctx.db.scalar(select(Book.id).where(Book.campus_id == ctx.campus_id, Book.isbn == body.isbn))
        if hit and hit != exclude:
            raise HTTPException(409, "Another title already has this ISBN; add copies to it instead")


def _add_copies(ctx: Ctx, book: Book, body: CopiesIn) -> list[BookCopy]:
    if body.accession_nos:
        taken = set(ctx.db.scalars(select(BookCopy.accession_no).where(
            BookCopy.campus_id == ctx.campus_id, func.lower(BookCopy.accession_no).in_([a.lower() for a in body.accession_nos]))))
        if taken:
            raise HTTPException(409, f"Accession number(s) already used: {', '.join(sorted(taken))}")
    numbers = body.accession_nos or [svc.next_accession(ctx.db, ctx.campus_id) for _ in range(body.count)]
    out = [BookCopy(campus_id=ctx.campus_id, accession_no=a, status="available", condition=body.condition,
                    acquired_on=body.acquired_on or date.today(), source=body.source) for a in numbers]
    book.copies.extend(out)
    ctx.db.flush()
    return out


def _book_out(ctx: Ctx, b: Book, counts: dict | None = None) -> dict:
    cat = ctx.db.get(BookCategory, b.category_id) if b.category_id else None
    c = counts if counts is not None else {s: sum(1 for x in b.copies if x.status == s) for s in ("available", "issued")}
    total = counts.get("total") if counts is not None else len(b.copies)
    return {"id": b.id, "title": b.title, "author": b.author, "publisher": b.publisher, "isbn": b.isbn,
            "edition": b.edition, "publish_year": b.publish_year, "language": b.language,
            "category_id": b.category_id, "category": cat.name if cat else None, "shelf": b.shelf,
            "price": _s(b.price), "notes": b.notes, "is_active": b.is_active, "copies_total": total or 0,
            "copies_available": c.get("available", 0), "copies_issued": c.get("issued", 0)}


@router.get("/books")
def list_books(q: str | None = None, category_id: int | None = None, available: bool = False,
               include_inactive: bool = False, page: int = 1, page_size: int = 50,
               ctx: Ctx = Depends(require("library.view"))):
    stmt = select(Book).where(Book.campus_id == ctx.campus_id)
    if not include_inactive:
        stmt = stmt.where(Book.is_active.is_(True))
    if category_id:
        stmt = stmt.where(Book.category_id == category_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        acc = select(BookCopy.book_id).where(BookCopy.campus_id == ctx.campus_id, BookCopy.accession_no.ilike(like))
        conds = [Book.title.ilike(like), Book.author.ilike(like), Book.publisher.ilike(like), Book.id.in_(acc)]
        digits = re.sub(r"[^0-9Xx]", "", q)
        if len(digits) >= 4:
            conds.append(Book.isbn.ilike(f"%{digits.upper()}%"))
        stmt = stmt.where(or_(*conds))
    if available:
        stmt = stmt.where(Book.id.in_(select(BookCopy.book_id).where(BookCopy.status == "available")))
    rows, total = paginate(ctx.db, stmt.order_by(Book.title), page, page_size)
    ids = [b.id for b in rows] or [0]
    counts: dict[int, dict] = {}
    for bid, status, n in ctx.db.execute(select(BookCopy.book_id, BookCopy.status, func.count())
                                         .where(BookCopy.book_id.in_(ids)).group_by(BookCopy.book_id, BookCopy.status)):
        d = counts.setdefault(bid, {"total": 0})
        d[status] = n
        d["total"] += n
    return {"items": [_book_out(ctx, b, counts.get(b.id, {"total": 0})) for b in rows], "total": total}


@router.post("/books", status_code=201)
def create_book(body: NewBookIn, ctx: Ctx = Depends(require("library.create"))):
    _check_book(ctx, body)
    b = Book(campus_id=ctx.campus_id, **body.model_dump(exclude={"copies"}))
    b.title = b.title.strip()
    ctx.db.add(b)
    ctx.db.flush()
    copies = _add_copies(ctx, b, body.copies) if body.copies.count else []
    audit_ctx(ctx, "create", "library_book", b.id, f"Catalogued '{b.title}' with {len(copies)} copy(ies)")
    ctx.db.commit()
    return _book_out(ctx, b)


@router.get("/books/{book_id}")
def get_book(book_id: int, ctx: Ctx = Depends(require("library.view"))):
    b = _book(ctx, book_id)
    open_by_copy = {l.copy_id: l for l in ctx.db.scalars(select(LibraryLoan).where(
        LibraryLoan.copy_id.in_([c.id for c in b.copies] or [0]), LibraryLoan.status == "issued"))}
    copies = []
    for c in b.copies:
        loan = open_by_copy.get(c.id)
        copies.append({"id": c.id, "accession_no": c.accession_no, "status": c.status, "condition": c.condition,
                       "acquired_on": c.acquired_on, "source": c.source, "remarks": c.remarks,
                       "loan": {"id": loan.id, "due_date": loan.due_date, "borrower": svc.borrower_label(ctx.db, loan)} if loan else None})
    history = ctx.db.scalars(select(LibraryLoan).join(BookCopy, BookCopy.id == LibraryLoan.copy_id)
                             .where(BookCopy.book_id == b.id).order_by(LibraryLoan.issued_on.desc(), LibraryLoan.id.desc()).limit(30))
    return {**_book_out(ctx, b), "copies": copies, "history": [_loan_out(ctx, l) for l in history]}


@router.put("/books/{book_id}")
def update_book(book_id: int, body: BookIn, ctx: Ctx = Depends(require("library.edit"))):
    b = _book(ctx, book_id)
    _check_book(ctx, body, b.id)
    diff = apply_changes(b, {**body.model_dump(), "title": body.title.strip()})
    audit_ctx(ctx, "update", "library_book", b.id, f"Edited '{b.title}'", diff)
    ctx.db.commit()
    return _book_out(ctx, b)


@router.post("/books/{book_id}/copies", status_code=201)
def add_copies(book_id: int, body: CopiesIn, ctx: Ctx = Depends(require("library.create"))):
    b = _book(ctx, book_id)
    if body.count < 1:
        raise HTTPException(422, "Add at least one copy")
    copies = _add_copies(ctx, b, body)
    audit_ctx(ctx, "create", "library_copy", b.id, f"Added {len(copies)} copy(ies) of '{b.title}': "
              + ", ".join(c.accession_no for c in copies))
    ctx.db.commit()
    return {"accession_nos": [c.accession_no for c in copies]}


class CopyIn(BaseModel):
    status: str = Field(pattern=r"^(available|damaged|withdrawn)$")
    condition: str
    remarks: str | None = Field(default=None, max_length=300)


@router.put("/copies/{copy_id}")
def update_copy(copy_id: int, body: CopyIn, ctx: Ctx = Depends(require("library.edit"))):
    c = ctx.db.get(BookCopy, copy_id)
    if c is None or c.campus_id != ctx.campus_id:
        raise HTTPException(404, "Copy not found")
    if body.condition not in COPY_CONDITIONS:
        raise HTTPException(422, "Unknown condition")
    if c.status == "issued":
        raise HTTPException(409, "This copy is on loan; return it first")
    diff = apply_changes(c, body.model_dump())
    audit_ctx(ctx, "update", "library_copy", c.id, f"Copy {c.accession_no} of '{c.book.title}'", diff)
    ctx.db.commit()
    return {"id": c.id, "status": c.status}


@router.get("/copies/lookup")
def lookup_copy(accession_no: str, ctx: Ctx = Depends(require("library.view"))):
    c = ctx.db.scalar(select(BookCopy).where(BookCopy.campus_id == ctx.campus_id,
                                             func.lower(BookCopy.accession_no) == accession_no.strip().lower()))
    if c is None:
        raise HTTPException(404, f"No copy with accession number {accession_no}")
    loan = ctx.db.scalar(select(LibraryLoan).where(LibraryLoan.copy_id == c.id, LibraryLoan.status == "issued"))
    return {"id": c.id, "accession_no": c.accession_no, "status": c.status, "condition": c.condition,
            "book": _book_out(ctx, c.book), "loan": _loan_out(ctx, loan) if loan else None}


# ---------------------------------------------------------------- borrowers
@router.get("/borrowers")
def search_borrowers(q: str, ctx: Ctx = Depends(require("library.view"))):
    like = f"%{q.strip()}%"
    if len(q.strip()) < 2:
        return []
    out = []
    for st in ctx.db.scalars(select(Student).where(
            Student.campus_id == ctx.campus_id, Student.deleted_at.is_(None), Student.status == "active",
            or_(Student.first_name.ilike(like), Student.last_name.ilike(like), Student.admission_no.ilike(like),
                Student.father_name.ilike(like), Student.gr_no.ilike(like))).order_by(Student.first_name).limit(10)):
        out.append(_borrower_card(ctx, "student", st))
    for e in ctx.db.scalars(select(Employee).where(
            Employee.campus_id == ctx.campus_id, Employee.deleted_at.is_(None), Employee.status == "active",
            or_(Employee.full_name.ilike(like), Employee.employee_no.ilike(like))).order_by(Employee.full_name).limit(10)):
        out.append(_borrower_card(ctx, "employee", e))
    return out


def _borrower_card(ctx: Ctx, kind: str, who) -> dict:
    sid, eid = (who.id, None) if kind == "student" else (None, who.id)
    cfg = svc.settings(ctx.db, ctx.campus_id)
    loans = svc.open_loans(ctx.db, ctx.campus_id, sid, eid)
    if kind == "student":
        enr = active_enrollment(who)
        sec = ctx.db.get(Section, enr.section_id) if enr else None
        number, detail = who.admission_no, (f"{sec.label} · s/o {who.father_name}" if sec else who.father_name)
    else:
        number, detail = who.employee_no, who.designation
    return {"type": kind, "id": who.id, "name": who.full_name, "number": number, "detail": detail,
            "open_loans": len(loans), "limit": int(cfg[f"max_books_{kind}"]),
            "overdue": sum(1 for l in loans if l.due_date < date.today()),
            "unpaid_fines": str(svc.unpaid_fines(ctx.db, ctx.campus_id, sid, eid))}


@router.get("/borrowers/{kind}/{borrower_id}")
def borrower_detail(kind: str, borrower_id: int, ctx: Ctx = Depends(require("library.view"))):
    if kind not in ("student", "employee"):
        raise HTTPException(404, "Unknown borrower type")
    sid, eid = (borrower_id, None) if kind == "student" else (None, borrower_id)
    _, who = svc.borrower(ctx.db, ctx.campus_id, sid, eid)
    col = LibraryLoan.student_id if sid else LibraryLoan.employee_id
    loans = ctx.db.scalars(select(LibraryLoan).where(LibraryLoan.campus_id == ctx.campus_id, col == borrower_id)
                           .order_by(LibraryLoan.status != "issued", LibraryLoan.issued_on.desc()).limit(50))
    fines = ctx.db.scalars(select(LibraryFine).join(LibraryLoan, LibraryLoan.id == LibraryFine.loan_id)
                           .where(LibraryFine.campus_id == ctx.campus_id, col == borrower_id)
                           .order_by(LibraryFine.id.desc()).limit(50))
    return {**_borrower_card(ctx, kind, who), "loans": [_loan_out(ctx, l) for l in loans],
            "fines": [_fine_out(ctx, f) for f in fines]}


# ---------------------------------------------------------------- loans
def _loan_out(ctx: Ctx, l: LibraryLoan) -> dict:
    today = date.today()
    overdue = l.status == "issued" and l.due_date < today
    est = svc.late_fine(svc.settings(ctx.db, ctx.campus_id), l.due_date, today)[1] if overdue else Decimal(0)
    return {"id": l.id, "copy_id": l.copy_id, "accession_no": l.copy.accession_no, "book_id": l.copy.book_id,
            "title": l.copy.book.title, "author": l.copy.book.author, "borrower": svc.borrower_label(ctx.db, l),
            "issued_on": l.issued_on, "due_date": l.due_date, "returned_on": l.returned_on, "renewals": l.renewals,
            "status": "overdue" if overdue else l.status, "days_overdue": (today - l.due_date).days if overdue else 0,
            "estimated_fine": str(est), "return_condition": l.return_condition, "remarks": l.remarks,
            "last_reminder_on": l.last_reminder_on}


def _loan(ctx: Ctx, loan_id: int) -> LibraryLoan:
    l = ctx.db.get(LibraryLoan, loan_id)
    if l is None or l.campus_id != ctx.campus_id:
        raise HTTPException(404, "Loan not found")
    return l


@router.get("/loans")
def list_loans(status: str = "open", q: str | None = None, page: int = 1, page_size: int = 50,
               ctx: Ctx = Depends(require("library.view"))):
    stmt = select(LibraryLoan).join(BookCopy, BookCopy.id == LibraryLoan.copy_id).join(Book, Book.id == BookCopy.book_id)\
        .where(LibraryLoan.campus_id == ctx.campus_id)
    today = date.today()
    if status == "open":
        stmt = stmt.where(LibraryLoan.status == "issued")
    elif status == "overdue":
        stmt = stmt.where(LibraryLoan.status == "issued", LibraryLoan.due_date < today)
    elif status in ("returned", "lost"):
        stmt = stmt.where(LibraryLoan.status == status)
    elif status != "all":
        raise HTTPException(422, "Unknown status filter")
    if q and q.strip():
        like = f"%{q.strip()}%"
        st = select(Student.id).where(Student.campus_id == ctx.campus_id, or_(
            Student.first_name.ilike(like), Student.last_name.ilike(like), Student.admission_no.ilike(like)))
        em = select(Employee.id).where(Employee.campus_id == ctx.campus_id, or_(
            Employee.full_name.ilike(like), Employee.employee_no.ilike(like)))
        stmt = stmt.where(or_(Book.title.ilike(like), BookCopy.accession_no.ilike(like),
                              LibraryLoan.student_id.in_(st), LibraryLoan.employee_id.in_(em)))
    order = (LibraryLoan.due_date, LibraryLoan.id) if status in ("open", "overdue") else (LibraryLoan.issued_on.desc(), LibraryLoan.id.desc())
    rows, total = paginate(ctx.db, stmt.order_by(*order), page, page_size)
    return {"items": [_loan_out(ctx, l) for l in rows], "total": total}


class IssueIn(BaseModel):
    copy_id: int | None = None
    accession_no: str | None = None
    student_id: int | None = None
    employee_id: int | None = None
    issued_on: date | None = None
    due_date: date | None = None
    override: bool = False


@router.post("/loans", status_code=201)
def issue(body: IssueIn, ctx: Ctx = Depends(require("library.create"))):
    if body.override and not ctx.has("library.approve"):
        raise HTTPException(403, "Only someone who can approve library exceptions may override the borrowing rules")
    if body.copy_id:
        copy = ctx.db.get(BookCopy, body.copy_id)
    elif body.accession_no:
        copy = ctx.db.scalar(select(BookCopy).where(BookCopy.campus_id == ctx.campus_id,
                                                    func.lower(BookCopy.accession_no) == body.accession_no.strip().lower()))
    else:
        raise HTTPException(422, "Give the copy's accession number")
    if copy is None or copy.campus_id != ctx.campus_id:
        raise HTTPException(404, "Copy not found")
    issued_on = body.issued_on or date.today()
    if issued_on > date.today():
        raise HTTPException(422, "The issue date cannot be in the future")
    loan = svc.issue(ctx.db, campus_id=ctx.campus_id, copy=copy, student_id=body.student_id,
                     employee_id=body.employee_id, issued_on=issued_on, due_date=body.due_date,
                     user_id=ctx.user.id, override=body.override)
    who = svc.borrower_label(ctx.db, loan)
    audit_ctx(ctx, "create", "library_loan", loan.id,
              f"Issued {copy.accession_no} '{copy.book.title}' to {who['name']} ({who['number']}), due {loan.due_date:%d-%m-%Y}"
              + (" — rules overridden" if body.override else ""))
    ctx.db.commit()
    return _loan_out(ctx, loan)


class ReturnIn(BaseModel):
    returned_on: date | None = None
    condition: str = "good"
    damaged: bool = False
    damage_fine: Decimal = Field(default=Decimal(0), ge=0, le=1_000_000)
    remarks: str | None = Field(default=None, max_length=300)


def _fines_note(fines: list[LibraryFine]) -> str:
    return "; fines " + ", ".join(f"{f.kind} {f.amount}" for f in fines) if fines else ""


@router.post("/loans/{loan_id}/return")
def return_loan(loan_id: int, body: ReturnIn, ctx: Ctx = Depends(require("library.create"))):
    if body.condition not in COPY_CONDITIONS:
        raise HTTPException(422, "Unknown condition")
    on = body.returned_on or date.today()
    if on > date.today():
        raise HTTPException(422, "The return date cannot be in the future")
    loan = _loan(ctx, loan_id)
    fines = svc.return_loan(ctx.db, loan, returned_on=on, condition=body.condition, damaged=body.damaged,
                            damage_fine=body.damage_fine, remarks=body.remarks, user_id=ctx.user.id)
    audit_ctx(ctx, "update", "library_loan", loan.id, f"Returned {loan.copy.accession_no} '{loan.copy.book.title}'"
              + _fines_note(fines))
    ctx.db.commit()
    return {"loan": _loan_out(ctx, loan), "fines": [_fine_out(ctx, f) for f in fines]}


@router.post("/loans/{loan_id}/renew")
def renew(loan_id: int, ctx: Ctx = Depends(require("library.create"))):
    loan = svc.renew(ctx.db, _loan(ctx, loan_id), date.today())
    audit_ctx(ctx, "update", "library_loan", loan.id,
              f"Renewed {loan.copy.accession_no} until {loan.due_date:%d-%m-%Y}")
    ctx.db.commit()
    return _loan_out(ctx, loan)


class LostIn(BaseModel):
    amount: Decimal | None = Field(default=None, ge=0, le=1_000_000)
    remarks: str | None = Field(default=None, max_length=300)


@router.post("/loans/{loan_id}/lost")
def lost(loan_id: int, body: LostIn, ctx: Ctx = Depends(require("library.edit"))):
    loan = _loan(ctx, loan_id)
    fines = svc.mark_lost(ctx.db, loan, on=date.today(), amount=body.amount, remarks=body.remarks, user_id=ctx.user.id)
    audit_ctx(ctx, "update", "library_loan", loan.id, f"Reported lost: {loan.copy.accession_no} '{loan.copy.book.title}'"
              + _fines_note(fines))
    ctx.db.commit()
    return {"loan": _loan_out(ctx, loan), "fines": [_fine_out(ctx, f) for f in fines]}


@router.post("/reminders")
def reminders(ctx: Ctx = Depends(require("library.edit"))):
    prof, _ = _profile(ctx.db, ctx.campus_id)
    n = svc.send_overdue_reminders(ctx.db, ctx.campus_id, date.today(), ctx.user.id, prof.school_name if prof else "")
    audit_ctx(ctx, "notify", "library_loan", None, f"Queued {n} overdue reminder(s)")
    ctx.db.commit()
    return {"queued": n}


# ---------------------------------------------------------------- fines
def _fine_out(ctx: Ctx, f: LibraryFine) -> dict:
    return {"id": f.id, "fine_no": f.fine_no, "loan_id": f.loan_id, "kind": f.kind, "days": f.days,
            "amount": _s(f.amount), "status": f.status, "paid_on": f.paid_on, "method": f.method,
            "waived_reason": f.waived_reason, "notes": f.notes, "created_at": f.created_at,
            "title": f.loan.copy.book.title, "accession_no": f.loan.copy.accession_no,
            "borrower": svc.borrower_label(ctx.db, f.loan)}


def _fine(ctx: Ctx, fine_id: int) -> LibraryFine:
    f = ctx.db.get(LibraryFine, fine_id)
    if f is None or f.campus_id != ctx.campus_id:
        raise HTTPException(404, "Fine not found")
    return f


@router.get("/fines")
def list_fines(status: str = "unpaid", page: int = 1, page_size: int = 50,
               ctx: Ctx = Depends(require("library.view"))):
    stmt = select(LibraryFine).where(LibraryFine.campus_id == ctx.campus_id)
    if status != "all":
        stmt = stmt.where(LibraryFine.status == status)
    rows, total = paginate(ctx.db, stmt.order_by(LibraryFine.id.desc()), page, page_size)
    return {"items": [_fine_out(ctx, f) for f in rows], "total": total}


class PayIn(BaseModel):
    method: str = "cash"
    paid_on: date | None = None


@router.post("/fines/{fine_id}/pay")
def pay_fine(fine_id: int, body: PayIn, ctx: Ctx = Depends(require("library.create"))):
    if body.method not in METHODS:
        raise HTTPException(422, "Unknown payment method")
    on = body.paid_on or date.today()
    if on > date.today():
        raise HTTPException(422, "The payment date cannot be in the future")
    f = svc.pay_fine(ctx.db, _fine(ctx, fine_id), method=body.method, paid_on=on, user_id=ctx.user.id)
    audit_ctx(ctx, "create", "library_fine", f.id, f"Received fine {f.fine_no}: {f.amount} by {f.method}")
    ctx.db.commit()
    return _fine_out(ctx, f)


class WaiveIn(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/fines/{fine_id}/waive")
def waive_fine(fine_id: int, body: WaiveIn, ctx: Ctx = Depends(require("library.approve"))):
    f = svc.waive_fine(ctx.db, _fine(ctx, fine_id), reason=body.reason.strip(), user_id=ctx.user.id)
    audit_ctx(ctx, "approve", "library_fine", f.id, f"Waived fine {f.fine_no} ({f.amount}): {f.waived_reason}")
    ctx.db.commit()
    return _fine_out(ctx, f)


# ---------------------------------------------------------------- exports
@router.get("/export/catalogue.xlsx")
def export_catalogue(ctx: Ctx = Depends(require("library.export"))):
    rows = []
    for c in ctx.db.scalars(select(BookCopy).join(Book, Book.id == BookCopy.book_id)
                            .where(BookCopy.campus_id == ctx.campus_id).order_by(Book.title, BookCopy.accession_no)):
        b = c.book
        cat = ctx.db.get(BookCategory, b.category_id) if b.category_id else None
        rows.append([c.accession_no, b.title, b.author, b.publisher, b.isbn, b.edition, b.publish_year, b.language,
                     cat.name if cat else None, b.shelf, b.price, c.status, c.condition, c.acquired_on, c.source])
    wb = export.workbook()
    export.add_sheet(wb, "Library catalogue", ["Accession", "Title", "Author", "Publisher", "ISBN", "Edition", "Year",
                                               "Language", "Category", "Shelf", "Price", "Status", "Condition",
                                               "Acquired", "Source"], rows, money_cols={10},
                     subtitle=f"{len(rows)} copies · {date.today():%d-%m-%Y}")
    return export.xlsx_response(wb, "library-catalogue.xlsx")


@router.get("/export/loans.xlsx")
def export_loans(status: str = "open", ctx: Ctx = Depends(require("library.export"))):
    data = list_loans(status=status, q=None, page=1, page_size=500, ctx=ctx)["items"]
    rows = [[l["accession_no"], l["title"], l["borrower"]["name"], l["borrower"]["number"], l["borrower"]["detail"],
             l["issued_on"], l["due_date"], l["returned_on"], l["status"], l["days_overdue"], Decimal(l["estimated_fine"])]
            for l in data]
    wb = export.workbook()
    export.add_sheet(wb, f"Library loans ({status})", ["Accession", "Title", "Borrower", "No.", "Class / designation",
                                                       "Issued", "Due", "Returned", "Status", "Days overdue",
                                                       "Fine so far"], rows, money_cols={10},
                     subtitle=f"{date.today():%d-%m-%Y}")
    return export.xlsx_response(wb, f"library-loans-{status}.xlsx")
