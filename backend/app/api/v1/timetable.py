"""Timetable: bell schedule, working days, rooms, subject allocation, automatic generation,
manual editing with clash checks, class / teacher / room views, substitutions and printing."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import Ctx, get_ctx, require
from app.models import ClassSubject, Employee, SchoolProfile, Section, Subject
from app.models.timetable import (
    PERIOD_KINDS,
    ROOM_KINDS,
    WEEKDAYS,
    BellPeriod,
    Room,
    Substitution,
    TimetableAllocation,
    TimetableEntry,
)
from app.services import academic_pdf
from app.services import staff as staff_svc
from app.services import timetable as svc
from app.services.common import apply_changes, audit_ctx

router = APIRouter(prefix="/timetable", tags=["timetable"])
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"


def _pdf(data: bytes, name: str) -> Response:
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


def _bell(ctx: Ctx) -> list[BellPeriod]:
    return list(ctx.db.scalars(select(BellPeriod).where(BellPeriod.campus_id == ctx.campus_id).order_by(BellPeriod.seq)))


def _bell_out(b: BellPeriod) -> dict:
    return {"id": b.id, "seq": b.seq, "label": b.label, "kind": b.kind, "start_time": b.start_time,
            "end_time": b.end_time}


# ---------------------------------------------------------------- settings
@router.get("/settings")
def settings(ctx: Ctx = Depends(require("timetable.view"))):
    days = staff_svc.working_days(ctx.db, ctx.campus_id)
    return {"bell": [_bell_out(b) for b in _bell(ctx)], "working_days": days,
            "weekdays": list(WEEKDAYS), "period_kinds": list(PERIOD_KINDS)}


class BuildIn(BaseModel):
    start: str = Field(pattern=TIME)
    assembly_minutes: int = Field(default=15, ge=0, le=60)
    period_minutes: int = Field(default=35, ge=20, le=90)
    periods: int = Field(default=8, ge=1, le=12)
    break_after: int = Field(default=4, ge=0, le=12)
    break_minutes: int = Field(default=30, ge=0, le=90)


@router.post("/bell/preview")
def preview_bell(body: BuildIn, ctx: Ctx = Depends(require("timetable.edit"))):
    """Work out a schedule from simple settings; nothing is saved until the bell schedule is saved."""
    return svc.build_schedule(body.start, body.assembly_minutes, body.period_minutes, body.periods,
                              body.break_after, body.break_minutes)


class SlotIn(BaseModel):
    id: int | None = None
    label: str = Field(min_length=1, max_length=30)
    kind: str
    start_time: str = Field(pattern=TIME)
    end_time: str = Field(pattern=TIME)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in PERIOD_KINDS:
            raise ValueError("kind must be assembly, period or break")
        return v


@router.put("/bell")
def save_bell(body: list[SlotIn], ctx: Ctx = Depends(require("timetable.edit"))):
    rows = [r.model_dump() for r in body]
    svc.validate_schedule(rows)
    current = {b.id: b for b in _bell(ctx)}
    keep = {r["id"] for r in rows if r["id"]}
    if keep - set(current):
        raise HTTPException(404, "A slot in the list no longer exists; reload and try again")
    removed = [b for i, b in current.items() if i not in keep]
    for b in removed:
        n = ctx.db.scalar(select(func.count()).select_from(TimetableEntry).where(TimetableEntry.period_id == b.id))
        if n:
            raise HTTPException(409, f"{b.label} has {n} timetable period(s). Clear them from the timetable "
                                     "before removing it, or keep the slot and change its times.")
    for r in rows:  # a slot that becomes a break cannot keep lessons
        if r["id"] and r["kind"] != "period" and current[r["id"]].kind == "period":
            n = ctx.db.scalar(select(func.count()).select_from(TimetableEntry).where(TimetableEntry.period_id == r["id"]))
            if n:
                raise HTTPException(409, f"{current[r['id']].label} has {n} lesson(s); clear them before making it a {r['kind']}")
    for b in removed:
        ctx.db.delete(b)
    ctx.db.flush()
    for b in current.values():  # free seq numbers before renumbering (unique per campus)
        if b.id in keep:
            b.seq = -b.id
    ctx.db.flush()
    for i, r in enumerate(rows, start=1):
        if r["id"]:
            b = current[r["id"]]
            b.seq, b.label, b.kind, b.start_time, b.end_time = i, r["label"], r["kind"], r["start_time"], r["end_time"]
        else:
            ctx.db.add(BellPeriod(campus_id=ctx.campus_id, seq=i, label=r["label"], kind=r["kind"],
                                  start_time=r["start_time"], end_time=r["end_time"]))
    ctx.db.flush()
    audit_ctx(ctx, "update", "bell_schedule", None, f"Saved bell schedule ({len(rows)} slots)")
    ctx.db.commit()
    return [_bell_out(b) for b in _bell(ctx)]


class DaysIn(BaseModel):
    working_days: list[int] = Field(min_length=1, max_length=7)


@router.put("/working-days")
def save_days(body: DaysIn, ctx: Ctx = Depends(require("timetable.edit"))):
    days = sorted(set(body.working_days))
    if any(d < 0 or d > 6 for d in days):
        raise HTTPException(422, "Days are 0 (Monday) to 6 (Sunday)")
    dropped = set(staff_svc.working_days(ctx.db, ctx.campus_id)) - set(days)
    if dropped:
        n = ctx.db.scalar(select(func.count()).select_from(TimetableEntry).where(
            TimetableEntry.campus_id == ctx.campus_id, TimetableEntry.weekday.in_(dropped)))
        if n:
            raise HTTPException(409, f"{n} lesson(s) are timetabled on "
                                     + ", ".join(WEEKDAYS[d] for d in sorted(dropped)) + "; clear them first")
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    if p is None:
        raise HTTPException(400, "Set up the school profile first")
    p.extra = {**(p.extra or {}), "working_days": days}
    audit_ctx(ctx, "update", "settings", p.id, "Working days: " + ", ".join(WEEKDAYS[d] for d in days))
    ctx.db.commit()
    return {"working_days": days}


# ---------------------------------------------------------------- rooms
class RoomIn(BaseModel):
    name: str = Field(min_length=1, max_length=30)
    kind: str = "classroom"
    capacity: int = Field(default=40, ge=1, le=500)
    is_active: bool = True

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in ROOM_KINDS:
            raise ValueError("Unknown room type")
        return v


def _room_out(r: Room) -> dict:
    return {"id": r.id, "name": r.name, "kind": r.kind, "capacity": r.capacity, "is_active": r.is_active}


@router.get("/rooms")
def list_rooms(ctx: Ctx = Depends(require("timetable.view"))):
    return [_room_out(r) for r in ctx.db.scalars(select(Room).where(Room.campus_id == ctx.campus_id).order_by(Room.name))]


@router.post("/rooms", status_code=201)
def create_room(body: RoomIn, ctx: Ctx = Depends(require("timetable.edit"))):
    r = Room(campus_id=ctx.campus_id, **{**body.model_dump(), "name": body.name.strip()})
    ctx.db.add(r)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, f"Room {body.name} already exists") from None
    audit_ctx(ctx, "create", "room", r.id, f"Added room {r.name}")
    ctx.db.commit()
    return _room_out(r)


@router.put("/rooms/{room_id}")
def update_room(room_id: int, body: RoomIn, ctx: Ctx = Depends(require("timetable.edit"))):
    r = ctx.db.get(Room, room_id)
    if r is None or r.campus_id != ctx.campus_id:
        raise HTTPException(404, "Room not found")
    diff = apply_changes(r, {**body.model_dump(), "name": body.name.strip()})
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, f"Room {body.name} already exists") from None
    audit_ctx(ctx, "update", "room", r.id, f"Updated room {r.name}", diff)
    ctx.db.commit()
    return _room_out(r)


@router.delete("/rooms/{room_id}", status_code=204)
def delete_room(room_id: int, ctx: Ctx = Depends(require("timetable.delete"))):
    r = ctx.db.get(Room, room_id)
    if r is None or r.campus_id != ctx.campus_id:
        raise HTTPException(404, "Room not found")
    used = ctx.db.scalar(select(func.count()).select_from(TimetableEntry).where(TimetableEntry.room_id == r.id))
    if used:
        raise HTTPException(409, f"Room {r.name} is used by {used} timetable period(s); mark it inactive instead")
    ctx.db.delete(r)
    audit_ctx(ctx, "delete", "room", room_id, f"Removed room {r.name}")
    ctx.db.commit()


# ---------------------------------------------------------------- allocations
def _section(ctx: Ctx, section_id: int) -> Section:
    s = ctx.db.get(Section, section_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Section not found")
    return s


@router.get("/overview")
def overview(ctx: Ctx = Depends(require("timetable.view"))):
    sess = ctx.current_session()
    per_week = len(svc.teaching_periods(ctx.db, ctx.campus_id)) * len(staff_svc.working_days(ctx.db, ctx.campus_id))
    alloc = dict(ctx.db.execute(select(TimetableAllocation.section_id, func.sum(TimetableAllocation.periods_per_week))
                                .where(TimetableAllocation.session_id == sess.id,
                                       TimetableAllocation.campus_id == ctx.campus_id)
                                .group_by(TimetableAllocation.section_id)).all())
    placed = dict(ctx.db.execute(select(TimetableEntry.section_id, func.count())
                                 .where(TimetableEntry.session_id == sess.id, TimetableEntry.campus_id == ctx.campus_id)
                                 .group_by(TimetableEntry.section_id)).all())
    no_teacher = dict(ctx.db.execute(select(TimetableEntry.section_id, func.count())
                                     .where(TimetableEntry.session_id == sess.id,
                                            TimetableEntry.campus_id == ctx.campus_id,
                                            TimetableEntry.employee_id.is_(None))
                                     .group_by(TimetableEntry.section_id)).all())
    return {"periods_per_week": per_week, "warnings": svc.capacity_warnings(ctx.db, ctx.campus_id, sess.id),
            "sections": [{"id": s.id, "label": s.label, "room": s.room, "allocated": int(alloc.get(s.id) or 0),
                          "placed": placed.get(s.id, 0), "without_teacher": no_teacher.get(s.id, 0)}
                         for s in svc.section_order(ctx.db, ctx.campus_id)]}


@router.get("/allocations")
def list_allocations(section_id: int, ctx: Ctx = Depends(require("timetable.view"))):
    sess = ctx.current_session()
    sec = _section(ctx, section_id)
    placed = dict(ctx.db.execute(select(TimetableEntry.subject_id, func.count()).where(
        TimetableEntry.session_id == sess.id, TimetableEntry.section_id == sec.id)
        .group_by(TimetableEntry.subject_id)).all())
    rows = []
    for a in ctx.db.scalars(select(TimetableAllocation).where(TimetableAllocation.session_id == sess.id,
                                                              TimetableAllocation.section_id == sec.id)):
        sub = ctx.db.get(Subject, a.subject_id)
        rows.append({"id": a.id, "subject_id": a.subject_id, "subject": sub.name, "code": sub.code,
                     "employee_id": a.employee_id, "room_id": a.room_id, "periods_per_week": a.periods_per_week,
                     "placed": placed.get(a.subject_id, 0)})
    class_subjects = [s for s in ctx.db.scalars(select(Subject).join(ClassSubject, ClassSubject.subject_id == Subject.id)
                                                .where(ClassSubject.class_id == sec.class_id).order_by(Subject.name))]
    return {"section": {"id": sec.id, "label": sec.label, "room": sec.room}, "items": rows,
            "class_subjects": [{"id": s.id, "name": s.name, "code": s.code} for s in class_subjects]}


class AllocIn(BaseModel):
    subject_id: int
    employee_id: int | None = None
    room_id: int | None = None
    periods_per_week: int = Field(ge=1, le=48)


@router.put("/allocations/{section_id}")
def save_allocations(section_id: int, body: list[AllocIn], ctx: Ctx = Depends(require("timetable.edit"))):
    sess = ctx.current_session()
    sec = _section(ctx, section_id)
    subj = [a.subject_id for a in body]
    if len(subj) != len(set(subj)):
        raise HTTPException(422, "Each subject can appear only once")
    for a in body:
        s = ctx.db.get(Subject, a.subject_id)
        if s is None or s.campus_id != ctx.campus_id:
            raise HTTPException(404, "Subject not found")
        if a.employee_id:
            e = ctx.db.get(Employee, a.employee_id)
            if e is None or e.campus_id != ctx.campus_id or e.status != "active":
                raise HTTPException(404, "Teacher not found or no longer active")
        if a.room_id:
            r = ctx.db.get(Room, a.room_id)
            if r is None or r.campus_id != ctx.campus_id:
                raise HTTPException(404, "Room not found")
    existing = {a.subject_id: a for a in ctx.db.scalars(select(TimetableAllocation).where(
        TimetableAllocation.session_id == sess.id, TimetableAllocation.section_id == sec.id))}
    for sid, a in existing.items():
        if sid not in subj:
            ctx.db.delete(a)
    for a in body:
        cur = existing.get(a.subject_id)
        if cur is None:
            ctx.db.add(TimetableAllocation(campus_id=ctx.campus_id, session_id=sess.id, section_id=sec.id,
                                           **a.model_dump()))
        else:
            cur.employee_id, cur.room_id, cur.periods_per_week = a.employee_id, a.room_id, a.periods_per_week
    ctx.db.flush()
    per_week = len(svc.teaching_periods(ctx.db, ctx.campus_id)) * len(staff_svc.working_days(ctx.db, ctx.campus_id))
    total = sum(a.periods_per_week for a in body)
    audit_ctx(ctx, "update", "timetable_allocation", sec.id, f"Allocated {total} periods/week for {sec.label}")
    ctx.db.commit()
    return {"total": total, "per_week": per_week,
            "warning": f"{total} periods allocated but the week has only {per_week}" if total > per_week else None}


class SectionsIn(BaseModel):
    section_ids: list[int] = Field(default_factory=list)


def _targets(ctx: Ctx, ids: list[int]) -> list[int]:
    if not ids:
        return [s.id for s in svc.section_order(ctx.db, ctx.campus_id)]
    return [_section(ctx, i).id for i in ids]


@router.post("/allocations/suggest")
def suggest(body: SectionsIn, ctx: Ctx = Depends(require("timetable.edit"))):
    sess = ctx.current_session()
    n = svc.suggest_allocations(ctx.db, ctx.campus_id, sess.id, _targets(ctx, body.section_ids))
    audit_ctx(ctx, "create", "timetable_allocation", None, f"Suggested {n} subject allocation(s)")
    ctx.db.commit()
    return {"added": n}


# ---------------------------------------------------------------- generation & editing
class GenerateIn(SectionsIn):
    max_same_per_day: int = Field(default=2, ge=1, le=4)
    seed: int = Field(default=7, ge=0, le=1_000_000)


@router.post("/generate")
def generate(body: GenerateIn, ctx: Ctx = Depends(require("timetable.edit"))):
    sess = ctx.current_session()
    ids = _targets(ctx, body.section_ids)
    res = svc.generate(ctx.db, ctx.campus_id, sess.id, ids, max_same_per_day=body.max_same_per_day, seed=body.seed)
    audit_ctx(ctx, "generate", "timetable", None,
              f"Generated timetable for {len(ids)} section(s): {res['placed']} placed, "
              f"{sum(u['periods'] for u in res['unplaced'])} not placed")
    ctx.db.commit()
    return res


class ClearIn(SectionsIn):
    include_locked: bool = False


@router.post("/clear")
def clear(body: ClearIn, ctx: Ctx = Depends(require("timetable.delete"))):
    sess = ctx.current_session()
    ids = [_section(ctx, i).id for i in body.section_ids]
    if not ids:
        raise HTTPException(422, "Choose the classes to clear")
    q = select(TimetableEntry).where(TimetableEntry.session_id == sess.id, TimetableEntry.section_id.in_(ids))
    if not body.include_locked:
        q = q.where(TimetableEntry.locked.is_(False))
    n = 0
    for e in ctx.db.scalars(q):
        ctx.db.delete(e)
        n += 1
    audit_ctx(ctx, "delete", "timetable", None, f"Cleared {n} period(s) from {len(ids)} section(s)")
    ctx.db.commit()
    return {"removed": n}


@router.get("/grid")
def get_grid(section_id: int | None = None, employee_id: int | None = None, room_id: int | None = None,
             ctx: Ctx = Depends(require("timetable.view"))):
    if not (section_id or employee_id or room_id):
        raise HTTPException(422, "Choose a class, teacher or room")
    sess = ctx.current_session()
    if section_id:
        _section(ctx, section_id)
    return {"bell": [_bell_out(b) for b in _bell(ctx)],
            "working_days": staff_svc.working_days(ctx.db, ctx.campus_id),
            "entries": svc.grid(ctx.db, ctx.campus_id, sess.id, section_id=section_id, employee_id=employee_id,
                                room_id=room_id)}


@router.get("/mine")
def my_timetable(ctx: Ctx = Depends(get_ctx)):
    emp = staff_svc.employee_for_user(ctx.db, ctx.user.id)
    if emp is None or emp.campus_id != ctx.campus_id:
        return {"employee": None, "bell": [], "working_days": [], "entries": [], "substitutions": []}
    sess = ctx.current_session()
    today = date.today()
    subs = []
    for s in ctx.db.scalars(select(Substitution).where(Substitution.substitute_id == emp.id,
                                                       Substitution.on_date >= today)
                            .order_by(Substitution.on_date).limit(30)):
        e = ctx.db.get(TimetableEntry, s.entry_id)
        b = ctx.db.get(BellPeriod, s.period_id)
        subs.append({"date": s.on_date, "period": b.label, "time": f"{b.start_time}–{b.end_time}",
                     "section": ctx.db.get(Section, e.section_id).label, "subject": ctx.db.get(Subject, e.subject_id).name})
    return {"employee": {"id": emp.id, "full_name": emp.full_name}, "bell": [_bell_out(b) for b in _bell(ctx)],
            "working_days": staff_svc.working_days(ctx.db, ctx.campus_id),
            "entries": svc.grid(ctx.db, ctx.campus_id, sess.id, employee_id=emp.id), "substitutions": subs}


class CellIn(BaseModel):
    section_id: int
    weekday: int = Field(ge=0, le=6)
    period_id: int
    subject_id: int
    employee_id: int | None = None
    room_id: int | None = None
    locked: bool = True


@router.put("/cell")
def set_cell(body: CellIn, ctx: Ctx = Depends(require("timetable.edit"))):
    """Place or change one lesson by hand. Refused (409) if the teacher or room is busy then."""
    sess = ctx.current_session()
    sec = _section(ctx, body.section_id)
    b = ctx.db.get(BellPeriod, body.period_id)
    if b is None or b.campus_id != ctx.campus_id:
        raise HTTPException(404, "Period not found")
    if b.kind != "period":
        raise HTTPException(422, f"{b.label} is not a teaching period")
    if body.weekday not in staff_svc.working_days(ctx.db, ctx.campus_id):
        raise HTTPException(422, f"{WEEKDAYS[body.weekday]} is not a working day")
    sub = ctx.db.get(Subject, body.subject_id)
    if sub is None or sub.campus_id != ctx.campus_id:
        raise HTTPException(404, "Subject not found")
    if body.employee_id:
        t = ctx.db.get(Employee, body.employee_id)
        if t is None or t.campus_id != ctx.campus_id or t.status != "active":
            raise HTTPException(404, "Teacher not found or no longer active")
    if body.room_id:
        r = ctx.db.get(Room, body.room_id)
        if r is None or r.campus_id != ctx.campus_id:
            raise HTTPException(404, "Room not found")
    cur = ctx.db.scalar(select(TimetableEntry).where(TimetableEntry.session_id == sess.id,
                                                     TimetableEntry.section_id == sec.id,
                                                     TimetableEntry.weekday == body.weekday,
                                                     TimetableEntry.period_id == b.id))
    why = svc.clash(ctx.db, sess.id, body.weekday, b.id, section_id=sec.id, employee_id=body.employee_id,
                    room_id=body.room_id, ignore_entry_id=cur.id if cur else None)
    if why:
        raise HTTPException(409, why)
    if cur is None:
        cur = TimetableEntry(campus_id=ctx.campus_id, session_id=sess.id, section_id=sec.id, weekday=body.weekday,
                             period_id=b.id)
        ctx.db.add(cur)
    cur.subject_id, cur.employee_id, cur.room_id, cur.locked = body.subject_id, body.employee_id, body.room_id, body.locked
    try:
        ctx.db.flush()
    except IntegrityError:  # a concurrent edit took the slot first
        ctx.db.rollback()
        raise HTTPException(409, "Someone else just used this teacher or room in this period; reload") from None
    audit_ctx(ctx, "update", "timetable", cur.id,
              f"{sec.label} {WEEKDAYS[body.weekday]} {b.label}: {sub.name}")
    ctx.db.commit()
    return svc.grid(ctx.db, ctx.campus_id, sess.id, section_id=sec.id)


@router.delete("/entries/{entry_id}", status_code=204)
def delete_entry(entry_id: int, ctx: Ctx = Depends(require("timetable.edit"))):
    e = ctx.db.get(TimetableEntry, entry_id)
    if e is None or e.campus_id != ctx.campus_id:
        raise HTTPException(404, "Period not found")
    ctx.db.delete(e)
    audit_ctx(ctx, "delete", "timetable", entry_id,
              f"Cleared {ctx.db.get(Section, e.section_id).label} {WEEKDAYS[e.weekday]} period")
    ctx.db.commit()


@router.get("/check")
def check(ctx: Ctx = Depends(require("timetable.view"))):
    """Problems in the saved timetable: lessons without a teacher, inactive teachers, sections
    over or under their allocation. (Teacher and room double-booking cannot be saved at all.)"""
    sess = ctx.current_session()
    issues = list(svc.capacity_warnings(ctx.db, ctx.campus_id, sess.id))
    for e in ctx.db.scalars(select(TimetableEntry).where(TimetableEntry.session_id == sess.id,
                                                         TimetableEntry.campus_id == ctx.campus_id,
                                                         TimetableEntry.employee_id.is_not(None))):
        t = ctx.db.get(Employee, e.employee_id)
        if t.status != "active":
            issues.append(f"{t.full_name} ({t.status}) still has {ctx.db.get(Section, e.section_id).label} "
                          f"on {WEEKDAYS[e.weekday]}")
    return {"issues": sorted(set(issues))}


# ---------------------------------------------------------------- substitutions
@router.get("/substitutions")
def substitutions(on: date, ctx: Ctx = Depends(require("timetable.view"))):
    sess = ctx.current_session()
    return svc.substitution_board(ctx.db, ctx.campus_id, sess.id, on)


class SubIn(BaseModel):
    on_date: date
    entry_id: int
    substitute_id: int
    reason: str | None = Field(default=None, max_length=200)


@router.post("/substitutions", status_code=201)
def assign(body: SubIn, ctx: Ctx = Depends(require("timetable.edit"))):
    sess = ctx.current_session()
    s = svc.assign_substitute(ctx.db, ctx.campus_id, sess.id, body.on_date, body.entry_id, body.substitute_id,
                              body.reason, ctx.user.id)
    try:
        ctx.db.flush()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "That teacher was just given another period at this time; reload") from None
    audit_ctx(ctx, "create", "substitution", s.id,
              f"{ctx.db.get(Employee, s.substitute_id).full_name} substitutes on {body.on_date:%d-%m-%Y}")
    ctx.db.commit()
    return {"id": s.id}


@router.delete("/substitutions/{sub_id}", status_code=204)
def remove_sub(sub_id: int, ctx: Ctx = Depends(require("timetable.edit"))):
    s = ctx.db.get(Substitution, sub_id)
    if s is None or s.campus_id != ctx.campus_id:
        raise HTTPException(404, "Substitution not found")
    ctx.db.delete(s)
    audit_ctx(ctx, "delete", "substitution", sub_id, f"Removed substitution on {s.on_date:%d-%m-%Y}")
    ctx.db.commit()


@router.get("/substitutions/pdf")
def substitutions_pdf(on: date, ctx: Ctx = Depends(require("timetable.print"))):
    sess = ctx.current_session()
    board = svc.substitution_board(ctx.db, ctx.campus_id, sess.id, on)
    return _pdf(academic_pdf.substitution_pdf(ctx.db, ctx.campus_id, board), f"substitutions-{on}.pdf")


# ---------------------------------------------------------------- printing
@router.get("/pdf")
def print_pdf(kind: str = Query(pattern=r"^(class|teacher|room)$"), ids: list[int] = Query(default=[]),
              ctx: Ctx = Depends(require("timetable.print"))):
    """Weekly timetable, one A4 landscape page per class, teacher or room. No ids = all of them."""
    sess = ctx.current_session()
    bell = _bell(ctx)
    days = staff_svc.working_days(ctx.db, ctx.campus_id)
    pages = []
    if kind == "class":
        secs = [_section(ctx, i) for i in ids] if ids else svc.section_order(ctx.db, ctx.campus_id)
        for s in secs:
            ct = ctx.db.get(Employee, s.class_teacher_id) if s.class_teacher_id else None
            entries = svc.grid(ctx.db, ctx.campus_id, sess.id, section_id=s.id)
            pages.append({"title": f"Class Timetable — {s.label}",
                          "subtitle": f"Class teacher: {ct.full_name if ct else '—'}" + (f" · Room {s.room}" if s.room else ""),
                          "entries": [{**e, "line1": e["subject"], "line2": e["teacher"] or ""} for e in entries]})
    elif kind == "teacher":
        q = select(Employee).where(Employee.campus_id == ctx.campus_id, Employee.deleted_at.is_(None))
        q = q.where(Employee.id.in_(ids)) if ids else q.where(Employee.status == "active",
                                                               Employee.employee_type == "teaching")
        for t in ctx.db.scalars(q.order_by(Employee.full_name)):
            entries = svc.grid(ctx.db, ctx.campus_id, sess.id, employee_id=t.id)
            if not entries and not ids:
                continue
            pages.append({"title": f"Teacher Timetable — {t.full_name}",
                          "subtitle": f"{t.designation} · {len(entries)} periods a week",
                          "entries": [{**e, "line1": e["section"], "line2": e["subject"]} for e in entries]})
    else:
        q = select(Room).where(Room.campus_id == ctx.campus_id)
        q = q.where(Room.id.in_(ids)) if ids else q.where(Room.is_active.is_(True))
        for r in ctx.db.scalars(q.order_by(Room.name)):
            entries = svc.grid(ctx.db, ctx.campus_id, sess.id, room_id=r.id)
            pages.append({"title": f"Room Timetable — {r.name}", "subtitle": f"{r.kind.title()} · {len(entries)} periods",
                          "entries": [{**e, "line1": e["section"], "line2": e["subject"]} for e in entries]})
    return _pdf(academic_pdf.timetable_pdf(ctx.db, ctx.campus_id, sess.name, pages, bell, days), f"timetable-{kind}.pdf")
