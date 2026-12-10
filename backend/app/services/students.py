"""Student admission, placement, promotion and withdrawal business rules."""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models import (
    AcademicSession,
    Enrollment,
    Guardian,
    SchoolProfile,
    Section,
    Student,
    StudentGuardian,
)
from app.services.common import next_number


def active_enrollment(student: Student, session_id: int | None = None) -> Enrollment | None:
    for e in reversed(student.enrollments):
        if e.status == "active" and (session_id is None or e.session_id == session_id):
            return e
    return None


def section_strength(db, section_id: int, session_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Enrollment).where(
        Enrollment.section_id == section_id, Enrollment.session_id == session_id,
        Enrollment.status == "active")) or 0


def check_capacity(db, section: Section, session_id: int) -> None:
    if section_strength(db, section.id, session_id) >= section.capacity:
        raise HTTPException(409, f"Section {section.label} is full (capacity {section.capacity})")


def next_roll_no(db, section_id: int, session_id: int) -> int:
    cur = db.scalar(select(func.max(Enrollment.roll_no)).where(
        Enrollment.section_id == section_id, Enrollment.session_id == session_id,
        Enrollment.status == "active"))
    return (cur or 0) + 1


def roll_taken(db, section_id: int, session_id: int, roll_no: int, exclude_id: int | None = None) -> bool:
    stmt = select(Enrollment.id).where(
        Enrollment.section_id == section_id, Enrollment.session_id == session_id,
        Enrollment.status == "active", Enrollment.roll_no == roll_no)
    if exclude_id:
        stmt = stmt.where(Enrollment.id != exclude_id)
    return db.scalar(stmt) is not None


def generate_admission_no(db, campus_id: int, admission_date: date) -> str:
    n = next_number(db, campus_id, f"admission:{admission_date.year}")
    return f"SMS-{admission_date.year}-{n:04d}"


def generate_gr_no(db, campus_id: int) -> str:
    # GR numbers are a running register; seed past the highest numeric GR used.
    n = next_number(db, campus_id, "gr_no")
    while db.scalar(select(Student.id).where(Student.campus_id == campus_id,
                                             Student.gr_no == str(n))):
        n = next_number(db, campus_id, "gr_no")
    return str(n)


def find_or_create_guardian(db, campus_id: int, data: dict) -> Guardian:
    """Reuse an existing guardian (matched by CNIC, else phone + name) to link siblings."""
    g = None
    if data.get("cnic"):
        g = db.scalar(select(Guardian).where(Guardian.campus_id == campus_id,
                                             Guardian.cnic == data["cnic"]))
    if g is None and data.get("phone"):
        g = db.scalar(select(Guardian).where(Guardian.campus_id == campus_id,
                                             Guardian.phone == data["phone"],
                                             func.lower(Guardian.full_name) ==
                                             data["full_name"].strip().lower()))
    if g is None:
        g = Guardian(campus_id=campus_id, **data)
        db.add(g)
        db.flush()
    else:
        for k, v in data.items():
            if v not in (None, "") and k not in ("cnic",):
                setattr(g, k, v)
    return g


def link_guardian(db, student: Student, guardian: Guardian, relation: str, primary: bool) -> None:
    exists = db.scalar(select(StudentGuardian).where(StudentGuardian.student_id == student.id,
                                                     StudentGuardian.guardian_id == guardian.id))
    if exists is None:
        db.add(StudentGuardian(student_id=student.id, guardian_id=guardian.id,
                               relation=relation, is_primary=primary))


def siblings(db, student: Student) -> list[Student]:
    gids = [l.guardian_id for l in student.guardian_links]
    if not gids:
        return []
    ids = set(db.scalars(select(StudentGuardian.student_id)
                         .where(StudentGuardian.guardian_id.in_(gids),
                                StudentGuardian.student_id != student.id)))
    if not ids:
        return []
    return list(db.scalars(select(Student).where(Student.id.in_(ids), Student.deleted_at.is_(None))))


def place_student(db, student: Student, section: Section, session: AcademicSession,
                  start: date, roll_no: int | None = None, remarks: str | None = None) -> Enrollment:
    check_capacity(db, section, session.id)
    if roll_no is None:
        roll_no = next_roll_no(db, section.id, session.id)
    elif roll_taken(db, section.id, session.id, roll_no):
        raise HTTPException(409, f"Roll number {roll_no} is already used in {section.label}")
    e = Enrollment(student_id=student.id, session_id=session.id, section_id=section.id,
                   roll_no=roll_no, status="active", start_date=start, remarks=remarks)
    db.add(e)
    db.flush()
    db.refresh(student)
    return e


def sibling_discount(db, campus_id: int) -> int:
    p = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id))
    return p.sibling_discount_percent if p else 0
