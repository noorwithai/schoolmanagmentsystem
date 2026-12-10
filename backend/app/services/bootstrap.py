"""Idempotent bootstrap: permissions/roles sync and first-time school setup."""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import MODULES, ROLE_DEFINITIONS
from app.core.security import hash_password
from app.models import (
    AcademicSession,
    Campus,
    FeeHead,
    Permission,
    Role,
    SchoolClass,
    SchoolProfile,
    Section,
    User,
)

DEFAULT_CLASSES = ["Playgroup", "Nursery", "Prep"] + [f"Class {i}" for i in range(1, 11)]
DEFAULT_FEE_HEADS = [
    ("Admission Fee", "ADM", "one_time", False),
    ("Monthly Tuition Fee", "TUITION", "monthly", True),
    ("Examination Fee", "EXAM", "exam", False),
    ("Registration Fee", "REG", "one_time", False),
    ("Annual Charges", "ANNUAL", "annual", False),
    ("Transport Fee", "TRANSPORT", "monthly", False),
    ("Computer Fee", "COMPUTER", "monthly", True),
    ("Library Fee", "LIBRARY", "annual", False),
]


def sync_permissions(db: Session) -> None:
    existing = {p.code: p for p in db.scalars(select(Permission))}
    first_run = not existing
    new_codes: set[str] = set()
    for module, actions in MODULES.items():
        for action in actions:
            code = f"{module}.{action}"
            if code not in existing:
                p = Permission(code=code, module=module, action=action,
                               description=f"{action.title()} {module.replace('_', ' ')}")
                db.add(p)
                existing[code] = p
                new_codes.add(code)
    db.flush()
    roles = {r.code: r for r in db.scalars(select(Role))}
    for code, (name, perms) in ROLE_DEFINITIONS.items():
        role = roles.get(code)
        if role is None:
            role = Role(code=code, name=name, is_system=True,
                        permissions=[existing[c] for c in sorted(perms)])
            db.add(role)
        elif role.is_system and code == "super_admin":
            # super admin always holds every permission, including newly added ones
            role.permissions = [existing[c] for c in sorted(perms)]
        elif role.is_system and not first_run and new_codes & perms:
            # a permission introduced by an update goes to the system roles defined to hold it;
            # whatever an administrator changed on the role before stays as it is
            have = {p.code for p in role.permissions}
            role.permissions.extend(existing[c] for c in sorted((new_codes & perms) - have))
    db.flush()


def prepare_campus(db: Session, campus_id: int) -> None:
    """Per-campus defaults that later modules need (idempotent, safe on every start)."""
    from app.services import documents, exams, finance, inspection, inventory, library, payroll, staff, timetable
    finance.ensure_defaults(db, campus_id)
    finance.backfill_fee_payments(db, campus_id)
    payroll.ensure_default_bonus_scheme(db, campus_id)
    exams.ensure_defaults(db, campus_id)
    documents.ensure_templates(db, campus_id)
    staff.ensure_defaults(db, campus_id)
    staff.finalize_separations(db, campus_id, date.today())
    timetable.ensure_defaults(db, campus_id)
    inspection.ensure_defaults(db, campus_id)
    library.ensure_defaults(db, campus_id)
    inventory.ensure_defaults(db, campus_id)


def prepare_all_campuses(db: Session) -> None:
    for cid in db.scalars(select(Campus.id)):
        prepare_campus(db, cid)


def is_initialized(db: Session) -> bool:
    return (db.scalar(select(func.count()).select_from(User)) or 0) > 0


def initialize_school(db: Session, *, school_name: str, campus_name: str, campus_code: str,
                      admin_username: str, admin_password: str, admin_full_name: str,
                      session_name: str, session_start: date, session_end: date,
                      address: str | None = None, phone: str | None = None,
                      create_default_classes: bool = True) -> User:
    sync_permissions(db)
    campus = Campus(name=campus_name, code=campus_code, address=address, phone=phone)
    db.add(campus)
    db.flush()
    db.add(SchoolProfile(campus_id=campus.id, school_name=school_name, address=address, phone=phone))
    db.add(AcademicSession(campus_id=campus.id, name=session_name, start_date=session_start,
                           end_date=session_end, is_current=True))
    if create_default_classes:
        for i, name in enumerate(DEFAULT_CLASSES):
            c = SchoolClass(campus_id=campus.id, name=name, display_order=i)
            db.add(c)
            db.flush()
            db.add(Section(campus_id=campus.id, class_id=c.id, name="A", capacity=40))
    for name, code, freq, disc in DEFAULT_FEE_HEADS:
        db.add(FeeHead(campus_id=campus.id, name=name, code=code, frequency=freq,
                       discount_applicable=disc))
    prepare_campus(db, campus.id)
    admin = User(username=admin_username.lower(), full_name=admin_full_name,
                 password_hash=hash_password(admin_password), campus_id=None,
                 roles=[db.scalar(select(Role).where(Role.code == "super_admin"))])
    db.add(admin)
    db.flush()
    return admin
