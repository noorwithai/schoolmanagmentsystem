"""Examination engine: defaults, marks entry rules, grace marks, result compilation
(percentages, grades, GPA, pass/fail, positions, attendance), approval & publication,
analysis, student history and combined annual results."""
from __future__ import annotations

import secrets
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models import (
    AcademicSession,
    ClassSubject,
    Employee,
    Enrollment,
    Exam,
    ExamMark,
    ExamPaper,
    ExamResult,
    ExamResultSubject,
    ExamType,
    GradeBand,
    GradingScale,
    SchoolClass,
    Section,
    Student,
    StudentAttendance,
    Subject,
    TeacherAssignment,
)
from app.models.exams import DEFAULT_EXAM_TYPES, DEFAULT_GRADE_BANDS

ZERO = Decimal("0")
HUNDRED = Decimal("100")
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I


def q2(v) -> Decimal:
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def new_code(n: int = 12) -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(n))


# ---------------------------------------------------------------- defaults
def ensure_defaults(db, campus_id: int) -> None:
    have = set(db.scalars(select(ExamType.code).where(ExamType.campus_id == campus_id)))
    for i, (code, name, ur) in enumerate(DEFAULT_EXAM_TYPES):
        if code not in have:
            db.add(ExamType(campus_id=campus_id, code=code, name=name, name_ur=ur, display_order=i,
                            is_system=True))
    if not db.scalar(select(GradingScale.id).where(GradingScale.campus_id == campus_id)):
        scale = GradingScale(campus_id=campus_id, name="Standard (A1–F)", is_default=True)
        scale.bands = [GradeBand(min_percent=Decimal(m), grade=g, gpa=gpa, remark=r, is_fail=f)
                       for m, g, gpa, r, f in DEFAULT_GRADE_BANDS]
        db.add(scale)
    db.flush()


def default_scale(db, campus_id: int) -> GradingScale:
    s = db.scalar(select(GradingScale).where(GradingScale.campus_id == campus_id,
                                             GradingScale.is_default.is_(True)))
    return s or db.scalar(select(GradingScale).where(GradingScale.campus_id == campus_id))


def band_for(bands: list[GradeBand], pct: Decimal) -> GradeBand:
    for b in sorted(bands, key=lambda b: b.min_percent, reverse=True):
        if pct >= b.min_percent:
            return b
    return min(bands, key=lambda b: b.min_percent)


def validate_bands(bands: list[tuple[Decimal, str]]) -> None:
    if not bands:
        raise HTTPException(422, "A grading scale needs at least one grade")
    mins = [m for m, _ in bands]
    if ZERO not in mins:
        raise HTTPException(422, "One grade must start at 0% so every percentage gets a grade")
    if len(set(mins)) != len(mins) or len({g for _, g in bands}) != len(bands):
        raise HTTPException(422, "Grades and their starting percentages must all be different")


# ---------------------------------------------------------------- rosters & access
def exam_classes(exam: Exam) -> list[int]:
    return sorted({p.class_id for p in exam.papers})


def roster(db, section_id: int, session_id: int) -> list[tuple[Enrollment, Student]]:
    return list(db.execute(
        select(Enrollment, Student).join(Student, Student.id == Enrollment.student_id)
        .where(Enrollment.section_id == section_id, Enrollment.session_id == session_id,
               Enrollment.status == "active", Student.deleted_at.is_(None))
        .order_by(Enrollment.roll_no, Student.first_name)).all())


def exam_sections(db, exam: Exam) -> list[Section]:
    classes = exam_classes(exam)
    if not classes:
        return []
    return list(db.scalars(select(Section).join(SchoolClass, SchoolClass.id == Section.class_id)
                           .where(Section.class_id.in_(classes), Section.is_active.is_(True))
                           .order_by(SchoolClass.display_order, Section.name)))


def optional_subjects(db, class_id: int) -> set[int]:
    return set(db.scalars(select(ClassSubject.subject_id).where(
        ClassSubject.class_id == class_id, ClassSubject.is_optional.is_(True))))


def teacher_employee(ctx) -> Employee | None:
    return ctx.db.scalar(select(Employee).where(Employee.user_id == ctx.user.id))


def can_enter(ctx, exam: Exam, section: Section, subject_id: int) -> bool:
    """Teachers may enter marks for their own subject in an assigned section, or for every
    subject of the section they are class teacher of. Other roles are limited by permission only."""
    if not ctx.is_teacher_only:
        return True
    emp = teacher_employee(ctx)
    if emp is None:
        return False
    if section.class_teacher_id == emp.id:
        return True
    return bool(ctx.db.scalar(select(TeacherAssignment.id).where(
        TeacherAssignment.employee_id == emp.id, TeacherAssignment.section_id == section.id,
        TeacherAssignment.session_id == exam.session_id,
        (TeacherAssignment.subject_id == subject_id) | TeacherAssignment.subject_id.is_(None))))


def paper_for(exam: Exam, class_id: int, subject_id: int) -> ExamPaper:
    p = next((p for p in exam.papers if p.class_id == class_id and p.subject_id == subject_id), None)
    if p is None:
        raise HTTPException(404, "This subject is not part of the exam for that class")
    return p


def require_open(exam: Exam) -> None:
    if exam.status != "open":
        raise HTTPException(409, "Marks are locked because the result has been compiled. "
                                 "Reopen the exam to change them.")


# ---------------------------------------------------------------- marks
def marksheet(db, exam: Exam, section: Section, paper: ExamPaper) -> dict:
    rows = roster(db, section.id, exam.session_id)
    marks = {m.student_id: m for m in db.scalars(select(ExamMark).where(
        ExamMark.paper_id == paper.id, ExamMark.student_id.in_([s.id for _, s in rows])))} if rows else {}
    out = []
    for enr, st in rows:
        m = marks.get(st.id)
        out.append({"student_id": st.id, "roll_no": enr.roll_no, "full_name": st.full_name,
                    "admission_no": st.admission_no,
                    "theory": _s(m.theory) if m else None, "practical": _s(m.practical) if m else None,
                    "oral": _s(m.oral) if m else None, "is_absent": bool(m and m.is_absent),
                    "grace": _s(m.grace) if m else "0.00", "grace_reason": m.grace_reason if m else None,
                    "obtained": _s(m.obtained) if m else None, "remarks": m.remarks if m else None,
                    "entered": m is not None})
    return {"paper": paper_dict(paper), "section_id": section.id, "status": exam.status, "students": out,
            "entered": sum(1 for r in out if r["entered"]), "total": len(out)}


def _s(v) -> str | None:
    return None if v is None else str(q2(v))


def paper_dict(p: ExamPaper, names: dict | None = None) -> dict:
    return {"id": p.id, "class_id": p.class_id, "subject_id": p.subject_id,
            "subject": (names or {}).get(p.subject_id), "paper_date": p.paper_date,
            "start_time": p.start_time, "end_time": p.end_time, "venue": p.venue,
            "theory_max": _s(p.theory_max), "practical_max": _s(p.practical_max), "oral_max": _s(p.oral_max),
            "total_max": _s(p.total_max), "pass_marks": _s(p.pass_marks)}


def save_marks(db, exam: Exam, section: Section, paper: ExamPaper, rows: list[dict], user_id: int) -> dict:
    """Upsert marks for one section+subject. A row with no marks and not absent clears the entry.
    Returns counts and a before/after list of changed students for the audit log."""
    db.refresh(exam, with_for_update=True)  # serialise with compile/reopen
    require_open(exam)
    on_roll = {s.id for _, s in roster(db, section.id, exam.session_id)}
    existing = {m.student_id: m for m in db.scalars(select(ExamMark).where(
        ExamMark.paper_id == paper.id, ExamMark.student_id.in_(on_roll)))} if on_roll else {}
    limits = {"theory": paper.theory_max, "practical": paper.practical_max, "oral": paper.oral_max}
    changed: list[str] = []
    saved = cleared = 0
    seen: set[int] = set()
    for r in rows:
        sid = r["student_id"]
        if sid not in on_roll:
            raise HTTPException(422, f"Student {sid} is not on the roll of this section")
        if sid in seen:
            raise HTTPException(422, f"Student {sid} appears twice")
        seen.add(sid)
        m = existing.get(sid)
        before = None if m is None else ("ABS" if m.is_absent else str(q2(m.raw)))
        vals = {k: (None if r.get(k) in (None, "") else Decimal(str(r[k]))) for k in limits}
        if r.get("is_absent"):
            vals = dict.fromkeys(limits)
        else:
            for k, v in vals.items():
                if v is None:
                    continue
                if v < 0:
                    raise HTTPException(422, "Marks cannot be negative")
                if limits[k] == 0 and v != 0:
                    raise HTTPException(422, f"This paper has no {k} marks")
                if v > limits[k]:
                    raise HTTPException(422, f"{k.title()} marks {v} exceed the maximum of {limits[k]}")
        empty = not r.get("is_absent") and all(v is None for v in vals.values())
        if empty:
            if m is not None:
                db.delete(m)
                cleared += 1
                changed.append(f"{sid}: {before} -> cleared")
            continue
        if m is None:
            m = ExamMark(paper_id=paper.id, student_id=sid, grace=ZERO)
            db.add(m)
        m.theory, m.practical, m.oral = vals["theory"], vals["practical"], vals["oral"]
        m.is_absent = bool(r.get("is_absent"))
        m.remarks = (r.get("remarks") or None)
        m.entered_by_id = user_id
        if m.is_absent and m.grace:
            m.grace, m.grace_reason, m.grace_by_id = ZERO, None, None
        if not m.is_absent and m.raw + (m.grace or 0) > paper.total_max:
            m.grace = paper.total_max - m.raw  # grace never lifts a paper above full marks
        after = "ABS" if m.is_absent else str(q2(m.raw))
        if before != after:
            changed.append(f"{sid}: {before} -> {after}")
        saved += 1
    db.flush()
    return {"saved": saved, "cleared": cleared, "changed": changed}


def set_grace(db, exam: Exam, paper: ExamPaper, student_id: int, grace: Decimal, reason: str | None,
              user_id: int) -> ExamMark:
    db.refresh(exam, with_for_update=True)
    require_open(exam)
    m = db.scalar(select(ExamMark).where(ExamMark.paper_id == paper.id, ExamMark.student_id == student_id)
                  .with_for_update())
    if m is None:
        raise HTTPException(409, "Enter the marks for this student first")
    if m.is_absent:
        raise HTTPException(409, "Grace marks cannot be given to an absent student")
    grace = q2(grace)
    if grace < 0:
        raise HTTPException(422, "Grace marks cannot be negative")
    if grace > exam.max_grace_marks:
        raise HTTPException(422, f"Grace marks are limited to {exam.max_grace_marks} per paper in this exam")
    if m.raw + grace > paper.total_max:
        raise HTTPException(422, "Grace marks cannot take a paper above its full marks")
    if grace > 0 and not (reason and len(reason.strip()) >= 3):
        raise HTTPException(422, "A reason is required for grace marks")
    m.grace = grace
    m.grace_reason = reason.strip() if grace > 0 and reason else None
    m.grace_by_id = user_id if grace > 0 else None
    db.flush()
    return m


def missing_marks(db, exam: Exam) -> list[dict]:
    names = dict(db.execute(select(Subject.id, Subject.name)).all())
    out = []
    for sec in exam_sections(db, exam):
        on_roll = [s.id for _, s in roster(db, sec.id, exam.session_id)]
        if not on_roll:
            continue
        optional = optional_subjects(db, sec.class_id)
        for p in [p for p in exam.papers if p.class_id == sec.class_id and p.subject_id not in optional]:
            have = db.scalar(select(func.count()).select_from(ExamMark).where(
                ExamMark.paper_id == p.id, ExamMark.student_id.in_(on_roll))) or 0
            if have < len(on_roll):
                out.append({"section_id": sec.id, "section": sec.label, "subject_id": p.subject_id,
                            "subject": names.get(p.subject_id), "missing": len(on_roll) - have})
    return out


# ---------------------------------------------------------------- compile
def _attendance(db, student_id: int, start: date, end: date) -> tuple[Decimal | None, int | None]:
    t = Counter(dict(db.execute(select(StudentAttendance.status, func.count()).where(
        StudentAttendance.student_id == student_id, StudentAttendance.date >= start,
        StudentAttendance.date <= end).group_by(StudentAttendance.status)).all()))
    working = sum(v for k, v in t.items() if k != "holiday")
    if not working:
        return None, None
    attended = Decimal(t["present"] + t["late"]) + Decimal(t["half_day"]) / 2
    return attended, working


def competition_rank(items: list[tuple[int, Decimal]]) -> dict[int, int]:
    """1, 2, 2, 4 — equal scores share a position, the next one skips."""
    ranked = sorted(items, key=lambda x: x[1], reverse=True)
    out, prev, pos = {}, None, 0
    for i, (key, score) in enumerate(ranked, start=1):
        if score != prev:
            pos, prev = i, score
        out[key] = pos
    return out


def compile_exam(db, exam: Exam, user_id: int) -> dict:
    db.refresh(exam, with_for_update=True)
    if exam.status != "open":
        raise HTTPException(409, "Only an open exam can be compiled")
    if not exam.papers:
        raise HTTPException(409, "Add subjects (papers) to the exam first")
    missing = missing_marks(db, exam)
    if missing:
        total = sum(m["missing"] for m in missing)
        detail = "; ".join(f"{m['section']} {m['subject']}: {m['missing']}" for m in missing[:8])
        raise HTTPException(409, f"Marks are missing for {total} paper(s) — {detail}"
                                 f"{' …' if len(missing) > 8 else ''}. Enter them or mark the student absent.")
    old = {r.student_id: r for r in db.scalars(select(ExamResult).where(ExamResult.exam_id == exam.id))}
    keep = {sid: (r.teacher_remarks, r.principal_remarks, r.verification_code) for sid, r in old.items()}
    for r in old.values():
        db.delete(r)
    db.flush()
    scale = db.get(GradingScale, exam.grading_scale_id)
    bands = list(scale.bands)
    gpa_on = all(b.gpa is not None for b in bands)
    session = db.get(AcademicSession, exam.session_id)
    att_from = exam.attendance_from or session.start_date
    papers_by_class: dict[int, list[ExamPaper]] = defaultdict(list)
    for p in exam.papers:
        papers_by_class[p.class_id].append(p)
    paper_ids = [p.id for p in exam.papers]
    marks = {(m.paper_id, m.student_id): m for m in db.scalars(
        select(ExamMark).where(ExamMark.paper_id.in_(paper_ids)))}
    results: list[ExamResult] = []
    for sec in exam_sections(db, exam):
        for enr, st in roster(db, sec.id, exam.session_id):
            subj, tmax, tobt, failed = [], ZERO, ZERO, 0
            for p in papers_by_class[sec.class_id]:
                m = marks.get((p.id, st.id))
                if m is None:
                    continue  # optional subject not taken
                obt = m.obtained
                pct = q2(obt * HUNDRED / p.total_max)
                b = band_for(bands, pct)
                passed = not m.is_absent and obt >= p.pass_marks
                failed += 0 if passed else 1
                tmax += p.total_max
                tobt += obt
                subj.append(ExamResultSubject(
                    paper_id=p.id, subject_id=p.subject_id, max_marks=p.total_max, theory=m.theory,
                    practical=m.practical, oral=m.oral, grace=m.grace or ZERO, obtained=q2(obt),
                    percentage=pct, grade=b.grade, gpa=b.gpa, passed=passed, is_absent=m.is_absent,
                    remarks=m.remarks))
            if not subj:
                continue
            pct = q2(tobt * HUNDRED / tmax)
            b = band_for(bands, pct)
            gpa = q2(sum(s.gpa for s in subj) / len(subj)) if gpa_on else None
            attended, working = _attendance(db, st.id, att_from, exam.end_date)
            tr, pr, code = keep.get(st.id, (None, None, None))
            r = ExamResult(exam_id=exam.id, student_id=st.id, class_id=sec.class_id, section_id=sec.id,
                           roll_no=enr.roll_no, total_max=tmax, total_obtained=q2(tobt), percentage=pct,
                           grade=b.grade, gpa=gpa,
                           result="pass" if failed == 0 and pct >= exam.pass_percent else "fail",
                           failed_subjects=failed, attendance_attended=attended, attendance_working=working,
                           teacher_remarks=tr, principal_remarks=pr, verification_code=code or new_code())
            r.subjects = subj
            results.append(r)
    eligible = [r for r in results if exam.rank_failed or r.result == "pass"]
    for key, attr in (("section_id", "section_position"), ("class_id", "class_position")):
        groups: dict[int, list[ExamResult]] = defaultdict(list)
        for r in eligible:
            groups[getattr(r, key)].append(r)
        for group in groups.values():
            ranks = competition_rank([(id(r), r.percentage) for r in group])
            for r in group:
                setattr(r, attr, ranks[id(r)])
    by_paper: dict[int, list[ExamResultSubject]] = defaultdict(list)
    for r in results:
        for s in r.subjects:
            if not s.is_absent:
                by_paper[s.paper_id].append(s)
    for rows in by_paper.values():
        ranks = competition_rank([(id(s), s.obtained) for s in rows])
        for s in rows:
            s.subject_position = ranks[id(s)]
    db.add_all(results)
    exam.status = "compiled"
    exam.compiled_by_id, exam.compiled_at = user_id, datetime.now(UTC)
    exam.approved_by_id = exam.approved_at = exam.published_by_id = exam.published_at = None
    db.flush()
    return {"students": len(results), "passed": sum(1 for r in results if r.result == "pass")}


def approve_exam(db, exam: Exam, user_id: int) -> None:
    db.refresh(exam, with_for_update=True)
    if exam.status != "compiled":
        raise HTTPException(409, "Only a compiled result can be approved")
    if exam.compiled_by_id == user_id:
        raise HTTPException(409, "The person who compiled the result cannot approve it")
    exam.status, exam.approved_by_id, exam.approved_at = "approved", user_id, datetime.now(UTC)


def publish_exam(db, exam: Exam, user_id: int, notify: bool) -> int:
    from app.services.messaging import queue_for_student_guardians
    db.refresh(exam, with_for_update=True)
    if exam.status != "approved":
        raise HTTPException(409, "Approve the result before publishing it")
    exam.status, exam.published_by_id, exam.published_at = "published", user_id, datetime.now(UTC)
    if not notify:
        return 0
    from app.services.pdf import _profile
    prof, _ = _profile(db, exam.campus_id)
    classes = dict(db.execute(select(SchoolClass.id, SchoolClass.name)).all())
    queued = 0
    for r in db.scalars(select(ExamResult).where(ExamResult.exam_id == exam.id)):
        st = db.get(Student, r.student_id)
        pos = f", position {r.section_position}" if r.section_position else ""
        queued += queue_for_student_guardians(
            db, st, "result_published",
            {"student_name": st.full_name, "exam_name": exam.name, "class_name": classes.get(r.class_id, ""),
             "percentage": f"{r.percentage}", "grade": r.grade, "result": r.result.upper(), "position": pos,
             "school_name": prof.school_name if prof else ""},
            dedupe=f"result:{exam.id}:{st.id}", user_id=user_id, related_type="exam", related_id=exam.id)
    return queued


def reopen_exam(db, exam: Exam) -> str:
    db.refresh(exam, with_for_update=True)
    if exam.status == "open":
        raise HTTPException(409, "The exam is already open")
    was = exam.status
    exam.status = "open"
    exam.approved_by_id = exam.approved_at = exam.published_by_id = exam.published_at = None
    return was


# ---------------------------------------------------------------- analysis & history
def analysis(db, exam: Exam, class_id: int | None = None) -> dict:
    if exam.status == "open":
        raise HTTPException(409, "Compile the result to see the analysis")
    rs = list(db.scalars(select(ExamResult).where(ExamResult.exam_id == exam.id,
                                                  *( [ExamResult.class_id == class_id] if class_id else []))))
    names = dict(db.execute(select(Subject.id, Subject.name)).all())
    sections = {s.id: s for s in db.scalars(select(Section).where(Section.id.in_({r.section_id for r in rs})))} if rs else {}
    students = {s.id: s for s in db.scalars(select(Student).where(Student.id.in_({r.student_id for r in rs})))} if rs else {}
    class_rows = db.execute(select(SchoolClass.id, SchoolClass.name, SchoolClass.display_order)).all()
    classes = {c.id: c.name for c in class_rows}
    order = {c.id: (c.display_order, c.name) for c in class_rows}  # school order, not alphabetical ("Class 10" < "Class 2")
    paper_rows: dict[int, list[ExamResultSubject]] = defaultdict(list)
    for r in rs:
        for s in r.subjects:
            paper_rows[s.paper_id].append(s)
    papers = {p.id: p for p in exam.papers}
    subjects = []
    for pid, rows in paper_rows.items():
        sat = [s for s in rows if not s.is_absent]
        p = papers[pid]
        subjects.append({
            "paper_id": pid, "class": classes.get(p.class_id), "class_id": p.class_id,
            "subject": names.get(p.subject_id), "max_marks": _s(p.total_max), "students": len(rows),
            "absent": len(rows) - len(sat),
            "average_percent": _s(sum((s.percentage for s in sat), ZERO) / len(sat)) if sat else None,
            "highest": _s(max(s.obtained for s in sat)) if sat else None,
            "lowest": _s(min(s.obtained for s in sat)) if sat else None,
            "passed": sum(1 for s in rows if s.passed),
            "pass_percent": _s(Decimal(sum(1 for s in rows if s.passed)) * HUNDRED / len(rows)),
            "grades": dict(Counter(s.grade for s in rows))})
    subjects.sort(key=lambda x: (order.get(x["class_id"], (0, "")), x["subject"] or ""))

    def group(key) -> list[dict]:
        g: dict[int, list[ExamResult]] = defaultdict(list)
        for r in rs:
            g[getattr(r, key)].append(r)
        out = []
        for k, rows in g.items():
            top = max(rows, key=lambda r: r.percentage)
            passed = sum(1 for r in rows if r.result == "pass")
            cid = sections[k].class_id if key == "section_id" else k
            out.append({"id": k, "name": sections[k].label if key == "section_id" else classes.get(k),
                        "_order": (order.get(cid, (0, "")), sections[k].name if key == "section_id" else ""),
                        "students": len(rows), "passed": passed,
                        "pass_percent": _s(Decimal(passed) * HUNDRED / len(rows)),
                        "average_percent": _s(sum((r.percentage for r in rows), ZERO) / len(rows)),
                        "top_student": students[top.student_id].full_name, "top_percent": _s(top.percentage)})
        out.sort(key=lambda x: x.pop("_order"))
        return out
    return {"exam_id": exam.id, "students": len(rs), "passed": sum(1 for r in rs if r.result == "pass"),
            "grades": dict(Counter(r.grade for r in rs)), "subjects": subjects,
            "sections": group("section_id"), "classes": group("class_id")}


def student_history(db, student_id: int, published_only: bool) -> list[dict]:
    statuses = ("published",) if published_only else ("compiled", "approved", "published")
    rows = db.execute(select(ExamResult, Exam).join(Exam, Exam.id == ExamResult.exam_id)
                      .where(ExamResult.student_id == student_id, Exam.status.in_(statuses))
                      .order_by(Exam.end_date)).all()
    names = dict(db.execute(select(Subject.id, Subject.name)).all())
    sessions = dict(db.execute(select(AcademicSession.id, AcademicSession.name)).all())
    return [{"exam_id": e.id, "exam": e.name, "exam_type": e.exam_type.name, "session": sessions.get(e.session_id),
             "end_date": e.end_date, "status": e.status, "result_id": r.id,
             "percentage": _s(r.percentage), "grade": r.grade, "gpa": _s(r.gpa), "result": r.result,
             "section_position": r.section_position, "class_position": r.class_position,
             "total_obtained": _s(r.total_obtained), "total_max": _s(r.total_max),
             "subjects": [{"subject": names.get(s.subject_id), "percentage": _s(s.percentage), "grade": s.grade,
                           "passed": s.passed, "is_absent": s.is_absent} for s in r.subjects]}
            for r, e in rows]


def annual(db, campus_id: int, exam_weights: list[tuple[int, Decimal]], class_id: int) -> dict:
    """Combine several compiled exams of one session into weighted annual results for a class.
    A subject or exam a student did not sit is left out and the remaining weights re-scaled."""
    if not exam_weights:
        raise HTTPException(422, "Choose at least one exam")
    if sum(w for _, w in exam_weights) != HUNDRED:
        raise HTTPException(422, "Exam weights must add up to 100%")
    exams = []
    for eid, w in exam_weights:
        e = db.get(Exam, eid)
        if e is None or e.campus_id != campus_id:
            raise HTTPException(404, "Exam not found")
        if e.status == "open":
            raise HTTPException(409, f"{e.name} is not compiled yet")
        exams.append((e, w))
    if len({e.session_id for e, _ in exams}) > 1:
        raise HTTPException(422, "All exams must belong to the same session")
    last = max(exams, key=lambda x: x[0].end_date)[0]
    bands = list(db.get(GradingScale, last.grading_scale_id).bands)
    names = dict(db.execute(select(Subject.id, Subject.name)).all())
    pass_pct: dict[int, Decimal] = {}
    for e, _ in sorted(exams, key=lambda x: x[0].end_date):
        for p in e.papers:
            if p.class_id == class_id:
                pass_pct[p.subject_id] = q2(p.pass_marks * HUNDRED / p.total_max)
    per_student: dict[int, dict] = {}
    for e, w in exams:
        for r in db.scalars(select(ExamResult).where(ExamResult.exam_id == e.id, ExamResult.class_id == class_id)):
            d = per_student.setdefault(r.student_id, {"section_id": r.section_id, "roll_no": r.roll_no,
                                                      "exams": {}, "subjects": defaultdict(dict)})
            d["section_id"], d["roll_no"] = r.section_id, r.roll_no  # latest placement wins
            d["exams"][e.id] = (w, r.percentage)
            for s in r.subjects:
                d["subjects"][s.subject_id][e.id] = (w, s.percentage, s.is_absent)
    out = []
    for sid, d in per_student.items():
        tw = sum(w for w, _ in d["exams"].values())
        overall = q2(sum(w * p for w, p in d["exams"].values()) / tw)
        subjects, failed = [], 0
        for subj_id, by_exam in d["subjects"].items():
            sw = sum(w for w, _, _ in by_exam.values())
            pct = q2(sum(w * p for w, p, _ in by_exam.values()) / sw)
            ok = pct >= pass_pct.get(subj_id, ZERO)
            failed += 0 if ok else 1
            subjects.append({"subject_id": subj_id, "subject": names.get(subj_id),
                             "exams": {str(k): str(v[1]) for k, v in by_exam.items()},
                             "percentage": str(pct), "grade": band_for(bands, pct).grade, "passed": ok})
        subjects.sort(key=lambda s: s["subject"] or "")
        out.append({"student_id": sid, "section_id": d["section_id"], "roll_no": d["roll_no"],
                    "exam_percentages": {str(k): str(v[1]) for k, v in d["exams"].items()},
                    "percentage": overall, "grade": band_for(bands, overall).grade,
                    "result": "pass" if failed == 0 and overall >= last.pass_percent else "fail",
                    "failed_subjects": failed, "subjects": subjects})
    eligible = [(r["student_id"], r["percentage"]) for r in out if last.rank_failed or r["result"] == "pass"]
    ranks = competition_rank(eligible)
    for r in out:
        r["class_position"] = ranks.get(r["student_id"])
        r["percentage"] = str(r["percentage"])
    sts = {s.id: s for s in db.scalars(select(Student).where(Student.id.in_(per_student)))} if per_student else {}
    for r in out:
        st = sts[r["student_id"]]
        r["full_name"], r["father_name"], r["admission_no"] = st.full_name, st.father_name, st.admission_no
    out.sort(key=lambda r: (r["section_id"], r["roll_no"] or 0, r["full_name"]))
    return {"class_id": class_id, "exams": [{"id": e.id, "name": e.name, "weight": str(w)} for e, w in exams],
            "grading_exam_id": last.id, "students": out}
