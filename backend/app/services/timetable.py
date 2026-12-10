"""Timetable rules: bell schedule, allocations, clash checks, the automatic generator and
daily substitutions.

The generator never produces a clash: it only places a period where the section, the teacher
and the room are all free, and the database enforces the same rule with unique indexes.
Periods it cannot place are reported, not forced."""
from __future__ import annotations

import random
from collections import defaultdict
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select

from app.models import (
    ClassSubject,
    Employee,
    EmployeeAttendance,
    SchoolClass,
    Section,
    Subject,
    TeacherAssignment,
)
from app.models.timetable import BellPeriod, Room, Substitution, TimetableAllocation, TimetableEntry
from app.services import staff as staff_svc


def _mins(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def build_schedule(start: str, assembly_minutes: int, period_minutes: int, periods: int,
                   break_after: int, break_minutes: int) -> list[dict]:
    """Bell schedule from simple settings (assembly, n periods, one break)."""
    if not 1 <= periods <= 12:
        raise HTTPException(422, "Periods per day must be between 1 and 12")
    if not 20 <= period_minutes <= 90:
        raise HTTPException(422, "A period must be 20 to 90 minutes")
    t = _mins(start)
    rows = []
    if assembly_minutes:
        rows.append({"label": "Assembly", "kind": "assembly", "start_time": _hhmm(t), "end_time": _hhmm(t + assembly_minutes)})
        t += assembly_minutes
    for i in range(1, periods + 1):
        rows.append({"label": f"Period {i}", "kind": "period", "start_time": _hhmm(t), "end_time": _hhmm(t + period_minutes)})
        t += period_minutes
        if i == break_after and break_minutes and i < periods:
            rows.append({"label": "Break", "kind": "break", "start_time": _hhmm(t), "end_time": _hhmm(t + break_minutes)})
            t += break_minutes
    if t >= 24 * 60:
        raise HTTPException(422, "The school day would run past midnight")
    return rows


def validate_schedule(rows: list[dict]) -> None:
    if not rows:
        raise HTTPException(422, "Add at least one period")
    if not any(r["kind"] == "period" for r in rows):
        raise HTTPException(422, "The day needs at least one teaching period")
    prev_end = None
    for r in rows:
        if r["kind"] not in ("assembly", "period", "break"):
            raise HTTPException(422, f"Unknown slot type {r['kind']}")
        if _mins(r["end_time"]) <= _mins(r["start_time"]):
            raise HTTPException(422, f"{r['label']}: the end time must be after the start time")
        if prev_end is not None and _mins(r["start_time"]) < prev_end:
            raise HTTPException(422, f"{r['label']} starts before the previous slot ends")
        prev_end = _mins(r["end_time"])


def ensure_defaults(db, campus_id: int) -> None:
    """A starting bell schedule from the school's opening time, if none exists yet."""
    if db.scalar(select(BellPeriod.id).where(BellPeriod.campus_id == campus_id).limit(1)) is not None:
        return
    p = staff_svc._profile(db, campus_id)
    start = p.school_start_time if p and p.school_start_time else "08:00"
    for i, r in enumerate(build_schedule(start, 15, 35, 8, 4, 30), start=1):
        db.add(BellPeriod(campus_id=campus_id, seq=i, **r))
    db.flush()


def teaching_periods(db, campus_id: int) -> list[BellPeriod]:
    return list(db.scalars(select(BellPeriod).where(BellPeriod.campus_id == campus_id, BellPeriod.kind == "period")
                           .order_by(BellPeriod.seq)))


def home_room(db, section: Section) -> Room | None:
    if not section.room:
        return None
    return db.scalar(select(Room).where(Room.campus_id == section.campus_id, Room.name == section.room,
                                        Room.is_active.is_(True)))


def suggest_allocations(db, campus_id: int, session_id: int, section_ids: list[int]) -> int:
    """Create missing allocations from class subjects and teacher assignments (never overwrites)."""
    n_periods = len(teaching_periods(db, campus_id)) * len(staff_svc.working_days(db, campus_id))
    added = 0
    for sid in section_ids:
        sec = db.get(Section, sid)
        subj = list(db.scalars(select(ClassSubject.subject_id).where(ClassSubject.class_id == sec.class_id)
                               .order_by(ClassSubject.id)))
        if not subj:
            continue
        have = set(db.scalars(select(TimetableAllocation.subject_id).where(
            TimetableAllocation.session_id == session_id, TimetableAllocation.section_id == sid)))
        teachers = {a.subject_id: a.employee_id for a in db.scalars(select(TeacherAssignment).where(
            TeacherAssignment.session_id == session_id, TeacherAssignment.section_id == sid,
            TeacherAssignment.subject_id.is_not(None)))}
        codes = {s.id: s.code for s in db.scalars(select(Subject).where(Subject.id.in_(subj)))}
        # core subjects get more periods; the rest share what is left of the week
        core = [s for s in subj if codes.get(s) in ("ENG", "URD", "MATH")]
        base = max(n_periods // max(len(subj), 1), 1)
        room = home_room(db, sec)
        for s in subj:
            if s in have:
                continue
            per = min(base + (1 if s in core and base < 7 else 0), 7)
            db.add(TimetableAllocation(campus_id=campus_id, session_id=session_id, section_id=sid, subject_id=s,
                                       employee_id=teachers.get(s), room_id=room.id if room else None,
                                       periods_per_week=per))
            added += 1
    db.flush()
    # trim when the suggestion overfills a section's week
    for sid in section_ids:
        rows = list(db.scalars(select(TimetableAllocation).where(
            TimetableAllocation.session_id == session_id, TimetableAllocation.section_id == sid)
            .order_by(TimetableAllocation.periods_per_week.desc())))
        i = 0
        while rows and sum(r.periods_per_week for r in rows) > n_periods and i < 500:
            r = rows[i % len(rows)]
            if r.periods_per_week > 1:
                r.periods_per_week -= 1
            i += 1
    db.flush()
    return added


# ---------------------------------------------------------------- clash checks
def clash(db, session_id: int, weekday: int, period_id: int, *, section_id: int, employee_id: int | None,
          room_id: int | None, ignore_entry_id: int | None = None) -> str | None:
    """Plain-language reason why a placement is impossible, or None."""
    def taken(*cond):
        q = select(TimetableEntry).where(TimetableEntry.session_id == session_id, TimetableEntry.weekday == weekday,
                                         TimetableEntry.period_id == period_id, *cond)
        if ignore_entry_id:
            q = q.where(TimetableEntry.id != ignore_entry_id)
        return db.scalar(q)
    if employee_id:
        e = taken(TimetableEntry.employee_id == employee_id)
        if e:
            return f"{db.get(Employee, employee_id).full_name} already teaches {db.get(Section, e.section_id).label} in this period"
    if room_id:
        e = taken(TimetableEntry.room_id == room_id)
        if e:
            return f"Room {db.get(Room, room_id).name} is already used by {db.get(Section, e.section_id).label} in this period"
    return None


# ---------------------------------------------------------------- generator
def generate(db, campus_id: int, session_id: int, section_ids: list[int], *, attempts: int = 40,
             max_same_per_day: int = 2, seed: int = 7) -> dict:
    """Replace the unlocked periods of the given sections with a clash-free timetable.

    Locked entries (placed by hand) and other sections' timetables are respected. Tries several
    orderings and keeps the one that places the most periods."""
    days = staff_svc.working_days(db, campus_id)
    periods = teaching_periods(db, campus_id)
    if not periods:
        raise HTTPException(422, "Set up the bell schedule first")
    slots = [(d, p.id) for d in days for p in periods]
    targets = set(section_ids)
    allocs = list(db.scalars(select(TimetableAllocation).where(
        TimetableAllocation.session_id == session_id, TimetableAllocation.section_id.in_(targets))))
    if not allocs:
        raise HTTPException(422, "No subject allocations for these classes. Add periods per week first.")
    existing = list(db.scalars(select(TimetableEntry).where(TimetableEntry.session_id == session_id,
                                                            TimetableEntry.campus_id == campus_id)))
    fixed = [e for e in existing if e.section_id not in targets or e.locked]
    sec_busy, t_busy, r_busy = set(), set(), set()
    day_count: dict = defaultdict(int)        # (section, subject, day) -> periods
    placed_fixed: dict = defaultdict(int)     # (section, subject) -> locked periods already there
    teacher_day: dict = defaultdict(int)      # (teacher, day) -> load
    slot_subject: dict = {}                   # (section, day, period) -> subject
    for e in fixed:
        sec_busy.add((e.section_id, e.weekday, e.period_id))
        slot_subject[(e.section_id, e.weekday, e.period_id)] = e.subject_id
        if e.employee_id:
            t_busy.add((e.employee_id, e.weekday, e.period_id))
            teacher_day[(e.employee_id, e.weekday)] += 1
        if e.room_id:
            r_busy.add((e.room_id, e.weekday, e.period_id))
        if e.section_id in targets:
            placed_fixed[(e.section_id, e.subject_id)] += 1
            day_count[(e.section_id, e.subject_id, e.weekday)] += 1
    period_pos = {p.id: i for i, p in enumerate(periods)}

    teacher_load = defaultdict(int)
    for a in allocs:
        if a.employee_id:
            teacher_load[a.employee_id] += a.periods_per_week
    need = []
    for a in allocs:
        left = a.periods_per_week - placed_fixed[(a.section_id, a.subject_id)]
        need += [a] * max(left, 0)

    best = None
    for attempt in range(attempts):
        rng = random.Random(seed * 1000 + attempt)
        order = sorted(need, key=lambda a: (-(teacher_load[a.employee_id] if a.employee_id else 0),
                                            -a.periods_per_week, rng.random()))
        sb, tb, rb = set(sec_busy), set(t_busy), set(r_busy)
        dc, td = defaultdict(int, day_count), defaultdict(int, teacher_day)
        ss = dict(slot_subject)
        out, unplaced = [], []
        for a in order:
            cands = []
            for d, pid in slots:
                if (a.section_id, d, pid) in sb:
                    continue
                if a.employee_id and (a.employee_id, d, pid) in tb:
                    continue
                if a.room_id and (a.room_id, d, pid) in rb:
                    continue
                same = dc[(a.section_id, a.subject_id, d)]
                if same >= max_same_per_day:
                    continue
                # spread a subject over the week; keep teachers' days balanced; small random tie-break
                score = same * 10 + (td[(a.employee_id, d)] if a.employee_id else 0) + rng.random()
                pos = period_pos[pid]
                if any(ss.get((a.section_id, d, periods[j].id)) == a.subject_id
                       for j in (pos - 1, pos + 1) if 0 <= j < len(periods)):
                    score += 3  # discourage back-to-back periods of one subject
                cands.append((score, period_pos[pid], d, pid))
            if not cands:
                unplaced.append(a)
                continue
            _, _, d, pid = min(cands)
            sb.add((a.section_id, d, pid))
            ss[(a.section_id, d, pid)] = a.subject_id
            if a.employee_id:
                tb.add((a.employee_id, d, pid))
                td[(a.employee_id, d)] += 1
            if a.room_id:
                rb.add((a.room_id, d, pid))
            dc[(a.section_id, a.subject_id, d)] += 1
            out.append((a, d, pid))
        if best is None or len(unplaced) < len(best[1]):
            best = (out, unplaced)
        if not unplaced:
            break

    out, unplaced = best
    for e in existing:
        if e.section_id in targets and not e.locked:
            db.delete(e)
    db.flush()
    for a, d, pid in out:
        db.add(TimetableEntry(campus_id=campus_id, session_id=session_id, section_id=a.section_id, weekday=d,
                              period_id=pid, subject_id=a.subject_id, employee_id=a.employee_id,
                              room_id=a.room_id, locked=False))
    db.flush()
    missing: dict = defaultdict(int)
    for a in unplaced:
        missing[(a.section_id, a.subject_id, a.employee_id)] += 1
    return {"placed": len(out), "kept": sum(placed_fixed.values()),
            "unplaced": [{"section": db.get(Section, s).label, "subject": db.get(Subject, sub).name,
                          "teacher": db.get(Employee, t).full_name if t else None, "periods": n}
                         for (s, sub, t), n in missing.items()]}


def capacity_warnings(db, campus_id: int, session_id: int) -> list[str]:
    per_week = len(teaching_periods(db, campus_id)) * len(staff_svc.working_days(db, campus_id))
    out = []
    by_sec, by_t = defaultdict(int), defaultdict(int)
    for a in db.scalars(select(TimetableAllocation).where(TimetableAllocation.session_id == session_id,
                                                          TimetableAllocation.campus_id == campus_id)):
        by_sec[a.section_id] += a.periods_per_week
        if a.employee_id:
            by_t[a.employee_id] += a.periods_per_week
    for sid, n in by_sec.items():
        if n > per_week:
            out.append(f"{db.get(Section, sid).label} needs {n} periods but the week has {per_week}")
    for eid, n in by_t.items():
        if n > per_week:
            out.append(f"{db.get(Employee, eid).full_name} is allocated {n} periods but the week has {per_week}")
    return out


# ---------------------------------------------------------------- substitutions
def absent_teachers(db, campus_id: int, on: date) -> set[int]:
    ids = set(db.scalars(select(EmployeeAttendance.employee_id).where(
        EmployeeAttendance.campus_id == campus_id, EmployeeAttendance.date == on,
        EmployeeAttendance.status.in_(("absent", "leave")))))
    return ids | staff_svc.on_leave(db, campus_id, on)


def substitution_board(db, campus_id: int, session_id: int, on: date) -> dict:
    if on.weekday() not in staff_svc.working_days(db, campus_id) or on in staff_svc.holidays(db, campus_id, on, on):
        return {"date": on, "working_day": False, "absent": [], "periods": []}
    absent = absent_teachers(db, campus_id, on)
    periods = {p.id: p for p in teaching_periods(db, campus_id)}
    entries = list(db.scalars(select(TimetableEntry).where(TimetableEntry.session_id == session_id,
                                                           TimetableEntry.campus_id == campus_id,
                                                           TimetableEntry.weekday == on.weekday())))
    subs = {s.entry_id: s for s in db.scalars(select(Substitution).where(Substitution.campus_id == campus_id,
                                                                        Substitution.on_date == on))}
    busy = defaultdict(set)   # period -> teachers teaching or substituting
    load = defaultdict(int)   # teacher -> periods today
    for e in entries:
        if e.employee_id and e.employee_id not in absent:
            busy[e.period_id].add(e.employee_id)
            load[e.employee_id] += 1
    for s in subs.values():
        busy[s.period_id].add(s.substitute_id)
        load[s.substitute_id] += 1
    teachers = list(db.scalars(select(Employee).where(Employee.campus_id == campus_id, Employee.status == "active",
                                                      Employee.deleted_at.is_(None),
                                                      Employee.employee_type == "teaching")
                               .order_by(Employee.full_name)))
    names = {t.id: t.full_name for t in teachers}
    rows = []
    for e in sorted((e for e in entries if e.employee_id in absent), key=lambda e: (periods[e.period_id].seq, e.section_id)):
        s = subs.get(e.id)
        free = [t for t in teachers if t.id not in absent and t.id not in busy[e.period_id]]
        free.sort(key=lambda t: (load[t.id], t.full_name))
        rows.append({"entry_id": e.id, "period_id": e.period_id, "period": periods[e.period_id].label,
                     "time": f"{periods[e.period_id].start_time}–{periods[e.period_id].end_time}",
                     "section": db.get(Section, e.section_id).label, "subject": db.get(Subject, e.subject_id).name,
                     "absent_teacher": names.get(e.employee_id) or db.get(Employee, e.employee_id).full_name,
                     "substitution_id": s.id if s else None, "substitute_id": s.substitute_id if s else None,
                     "substitute": names.get(s.substitute_id) if s else None,
                     "free_teachers": [{"id": t.id, "name": t.full_name, "periods_today": load[t.id]} for t in free]})
    absent_names = sorted(names.get(i) or db.get(Employee, i).full_name for i in absent
                          if db.get(Employee, i) and db.get(Employee, i).employee_type == "teaching")
    return {"date": on, "working_day": True, "absent": absent_names, "periods": rows}


def assign_substitute(db, campus_id: int, session_id: int, on: date, entry_id: int, substitute_id: int,
                      reason: str | None, user_id: int) -> Substitution:
    e = db.get(TimetableEntry, entry_id)
    if e is None or e.campus_id != campus_id or e.session_id != session_id:
        raise HTTPException(404, "Timetable period not found")
    if e.weekday != on.weekday():
        raise HTTPException(422, "That period is not on this weekday")
    t = db.get(Employee, substitute_id)
    if t is None or t.campus_id != campus_id or t.status != "active" or t.deleted_at:
        raise HTTPException(404, "Teacher not found")
    if substitute_id == e.employee_id:
        raise HTTPException(422, "The substitute must be a different teacher")
    if substitute_id in absent_teachers(db, campus_id, on):
        raise HTTPException(409, f"{t.full_name} is absent or on leave that day")
    own = db.scalar(select(TimetableEntry).where(TimetableEntry.session_id == session_id,
                                                 TimetableEntry.employee_id == substitute_id,
                                                 TimetableEntry.weekday == e.weekday,
                                                 TimetableEntry.period_id == e.period_id))
    if own:
        raise HTTPException(409, f"{t.full_name} teaches {db.get(Section, own.section_id).label} in this period")
    s = db.scalar(select(Substitution).where(Substitution.on_date == on, Substitution.entry_id == entry_id))
    other = db.scalar(select(Substitution).where(Substitution.on_date == on, Substitution.period_id == e.period_id,
                                                 Substitution.substitute_id == substitute_id,
                                                 *([Substitution.id != s.id] if s else [])))
    if other:
        raise HTTPException(409, f"{t.full_name} is already substituting in this period")
    if s is None:
        s = Substitution(campus_id=campus_id, on_date=on, entry_id=e.id, period_id=e.period_id,
                         absent_employee_id=e.employee_id, substitute_id=substitute_id, reason=reason,
                         created_by_id=user_id)
        db.add(s)
    else:
        s.substitute_id, s.reason, s.created_by_id = substitute_id, reason, user_id
    db.flush()
    return s


def grid(db, campus_id: int, session_id: int, *, section_id: int | None = None,
         employee_id: int | None = None, room_id: int | None = None) -> list[dict]:
    q = select(TimetableEntry).where(TimetableEntry.campus_id == campus_id, TimetableEntry.session_id == session_id)
    if section_id:
        q = q.where(TimetableEntry.section_id == section_id)
    if employee_id:
        q = q.where(TimetableEntry.employee_id == employee_id)
    if room_id:
        q = q.where(TimetableEntry.room_id == room_id)
    rows = list(db.scalars(q))
    subj = {s.id: s for s in db.scalars(select(Subject).where(Subject.id.in_({r.subject_id for r in rows})))} if rows else {}
    emps = {e.id: e for e in db.scalars(select(Employee).where(Employee.id.in_({r.employee_id for r in rows if r.employee_id})))} if rows else {}
    rooms = {r.id: r for r in db.scalars(select(Room).where(Room.id.in_({r.room_id for r in rows if r.room_id})))} if rows else {}
    secs = {s.id: s for s in db.scalars(select(Section).where(Section.id.in_({r.section_id for r in rows})))} if rows else {}
    return [{"id": r.id, "weekday": r.weekday, "period_id": r.period_id, "section_id": r.section_id,
             "section": secs[r.section_id].label, "subject_id": r.subject_id, "subject": subj[r.subject_id].name,
             "subject_code": subj[r.subject_id].code, "employee_id": r.employee_id,
             "teacher": emps[r.employee_id].full_name if r.employee_id else None,
             "room_id": r.room_id, "room": rooms[r.room_id].name if r.room_id else None, "locked": r.locked}
            for r in rows]


def section_order(db, campus_id: int) -> list[Section]:
    return sorted(db.scalars(select(Section).where(Section.campus_id == campus_id, Section.is_active.is_(True))),
                  key=lambda s: (db.get(SchoolClass, s.class_id).display_order, s.name))
