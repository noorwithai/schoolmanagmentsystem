"""Permission catalogue and default role → permission mapping.

Permission codes are "<module>.<action>". Actions: view, create, edit, delete,
approve, print, export. Enforcement happens on the backend via
`require_permission` in app.api.deps.
"""
from __future__ import annotations

ACTIONS = ("view", "create", "edit", "delete", "approve", "print", "export")

MODULES: dict[str, tuple[str, ...]] = {
    "dashboard": ("view",),
    "settings": ("view", "edit"),
    "campuses": ("view", "create", "edit", "delete"),
    "users": ("view", "create", "edit", "delete"),
    "roles": ("view", "create", "edit", "delete"),
    "audit": ("view", "export"),
    "sessions": ("view", "create", "edit", "delete"),
    "classes": ("view", "create", "edit", "delete"),
    "subjects": ("view", "create", "edit", "delete"),
    "students": ("view", "create", "edit", "delete", "print", "export", "approve"),
    "guardians": ("view", "create", "edit", "delete"),
    "attendance": ("view", "create", "edit", "approve", "print", "export"),
    "staff_attendance": ("view", "create", "edit", "approve", "print", "export"),
    "employees": ("view", "create", "edit", "delete", "approve", "print", "export"),  # approve = leave, separation
    "fees": ("view", "create", "edit", "delete", "approve", "print", "export"),
    "fee_payments": ("view", "create", "approve", "print", "export"),
    "finance": ("view", "create", "edit", "delete", "approve", "print", "export"),
    "payroll": ("view", "create", "edit", "approve", "print", "export"),
    "exams": ("view", "create", "edit", "delete", "approve", "print", "export"),
    "marks": ("view", "create", "edit", "approve"),
    "timetable": ("view", "create", "edit", "delete", "print"),
    "homework": ("view", "create", "edit", "delete", "print"),
    "inspection": ("view", "create", "edit", "delete", "print"),
    "library": ("view", "create", "edit", "delete", "approve", "print", "export"),  # approve = waive fines
    "transport": ("view", "create", "edit", "delete", "print", "export"),
    "inventory": ("view", "create", "edit", "delete", "print", "export"),  # create = stock in/out
    "communication": ("view", "create", "approve"),  # approve = provider settings, broadcasts
    "calendar": ("view", "create", "edit", "delete"),
    "documents": ("view", "print", "approve"),  # approve = revoke an issued certificate
    "reports": ("view", "print", "export"),
    "backup": ("view", "create", "approve"),
    "portal": ("view",),
}


def all_permission_codes() -> list[str]:
    return [f"{m}.{a}" for m, acts in MODULES.items() for a in acts]


def _mods(*modules: str, actions: tuple[str, ...] | None = None) -> set[str]:
    out: set[str] = set()
    for m in modules:
        for a in MODULES[m]:
            if actions is None or a in actions:
                out.add(f"{m}.{a}")
    return out


_ALL = set(all_permission_codes())
_ACADEMIC = ("sessions", "classes", "subjects", "students", "guardians", "attendance",
             "exams", "marks", "timetable", "homework", "inspection", "calendar")
_VIEW = ("view", "print", "export")

ROLE_DEFINITIONS: dict[str, tuple[str, set[str]]] = {
    "super_admin": ("Super Administrator", _ALL),
    "owner": ("School Owner", _ALL - {"backup.approve"}),
    "principal": (
        "Principal",
        _ALL - _mods("campuses", "roles", actions=("create", "delete")) - {"backup.approve"},
    ),
    "vice_principal": (
        "Vice Principal",
        _mods(*_ACADEMIC, "employees", "staff_attendance", "communication", "documents", "reports",
              "dashboard")
        | _mods("fees", "fee_payments", "finance", "payroll", actions=("view",)),
    ),
    "administrator": (
        "Administrator",
        _ALL - _mods("finance", "payroll", actions=("approve", "delete")) - {"backup.approve",
                                                                               "roles.delete"},
    ),
    "accountant": (
        "Accountant",
        (_mods("fees", "fee_payments", "finance", "payroll", "documents", "reports", "dashboard")
         | _mods("students", "guardians", "classes", "sessions", "employees", actions=("view",)))
        - {"fees.delete", "finance.delete", "fees.approve", "finance.approve", "payroll.approve",
           "fee_payments.approve", "documents.approve"},
    ),
    "exam_controller": (
        "Examination Controller",
        _mods("exams", "marks", "documents", "dashboard", "calendar")
        | _mods("students", "classes", "subjects", "sessions", "attendance", actions=("view",))
        | _mods("reports", actions=_VIEW),
    ),
    "class_teacher": (
        "Class Teacher",
        {"dashboard.view", "students.view", "students.print", "classes.view", "subjects.view",
         "sessions.view", "attendance.view", "attendance.create", "attendance.edit",
         "attendance.print", "exams.view", "marks.view", "marks.create", "marks.edit",
         "homework.view", "homework.create", "homework.edit", "homework.print",
         "timetable.view", "calendar.view", "communication.view", "documents.print"},
    ),
    "subject_teacher": (
        "Subject Teacher",
        {"dashboard.view", "students.view", "classes.view", "subjects.view", "sessions.view",
         "attendance.view", "exams.view", "marks.view", "marks.create", "marks.edit",
         "homework.view", "homework.create", "homework.edit", "timetable.view", "calendar.view"},
    ),
    "receptionist": (
        "Receptionist",
        {"dashboard.view", "students.view", "students.create", "students.edit", "students.print",
         "guardians.view", "guardians.create", "guardians.edit", "classes.view", "sessions.view",
         "calendar.view", "communication.view", "communication.create", "documents.print",
         "fees.view", "fee_payments.view"},
    ),
    "librarian": ("Librarian", _mods("library") | {"dashboard.view", "students.view",
                                                   "employees.view"}),
    "transport_manager": ("Transport Manager", _mods("transport") | {"dashboard.view",
                                                                     "students.view", "classes.view"}),
    "store_keeper": ("Store Keeper", _mods("inventory") | {"dashboard.view", "employees.view",
                                                           "classes.view"}),
    "parent": ("Parent", {"portal.view"}),
    "student": ("Student", {"portal.view"}),
}

# Roles whose data access is restricted to assigned sections / own children.
TEACHER_ROLES = {"class_teacher", "subject_teacher"}
PORTAL_ROLES = {"parent", "student"}
ALL_CAMPUS_ROLES = {"super_admin", "owner"}
