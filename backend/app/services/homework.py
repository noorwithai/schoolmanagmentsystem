"""Homework & diary rules: who may post for which section and subject, submissions,
and sending the day's diary to parents."""
from __future__ import annotations

from datetime import UTC, date, datetime

from fastapi import HTTPException
from sqlalchemy import select

from app.models import Section, Student, Subject, TeacherAssignment
from app.models.homework import KIND_LABELS, SUBMISSION_STATUSES, Homework, HomeworkSubmission
from app.services.exams import roster, teacher_employee


def can_post(ctx, section: Section, subject_id: int | None, session_id: int) -> bool:
    """Class teachers post for any subject of their section; subject teachers only for their
    own subjects (general notices without a subject need the class teacher). Others: permission only."""
    if not ctx.is_teacher_only:
        return True
    emp = teacher_employee(ctx)
    if emp is None:
        return False
    if section.class_teacher_id == emp.id:
        return True
    if subject_id is None:
        return False
    return bool(ctx.db.scalar(select(TeacherAssignment.id).where(
        TeacherAssignment.employee_id == emp.id, TeacherAssignment.section_id == section.id,
        TeacherAssignment.session_id == session_id,
        (TeacherAssignment.subject_id == subject_id) | TeacherAssignment.subject_id.is_(None))))


def get_for(ctx, hw_id: int, *, write: bool = False) -> Homework:
    hw = ctx.db.get(Homework, hw_id)
    if hw is None or hw.campus_id != ctx.campus_id:
        raise HTTPException(404, "Homework not found")
    sec = ctx.ensure_section_access(hw.section_id)
    if write and not can_post(ctx, sec, hw.subject_id, hw.session_id):
        raise HTTPException(403, "You do not teach this subject in this class")
    return hw


def submissions(db, hw: Homework) -> list[dict]:
    marks = {s.student_id: s for s in db.scalars(select(HomeworkSubmission).where(
        HomeworkSubmission.homework_id == hw.id))}
    out = []
    for enr, st in roster(db, hw.section_id, hw.session_id):
        m = marks.get(st.id)
        out.append({"student_id": st.id, "roll_no": enr.roll_no, "name": st.full_name,
                    "admission_no": st.admission_no, "status": m.status if m else None,
                    "checked_on": m.checked_on if m else None, "feedback": m.feedback if m else None})
    return out


def save_submissions(db, hw: Homework, rows: list[dict], user_id: int, today: date) -> int:
    if not hw.requires_submission:
        raise HTTPException(422, "This item does not track submissions")
    on_roll = {st.id for _, st in roster(db, hw.section_id, hw.session_id)}
    existing = {s.student_id: s for s in db.scalars(select(HomeworkSubmission).where(
        HomeworkSubmission.homework_id == hw.id))}
    n = 0
    for r in rows:
        sid = r["student_id"]
        if sid not in on_roll:
            raise HTTPException(422, "A student in the list is not on this section's roll")
        status = r.get("status")
        cur = existing.get(sid)
        if not status:
            if cur:
                db.delete(cur)
                n += 1
            continue
        if status not in SUBMISSION_STATUSES:
            raise HTTPException(422, f"Unknown status {status}")
        fb = (r.get("feedback") or "").strip() or None
        if cur is None:
            db.add(HomeworkSubmission(homework_id=hw.id, student_id=sid, status=status, checked_on=today,
                                      feedback=fb, marked_by_id=user_id))
            n += 1
        elif (cur.status, cur.feedback) != (status, fb):
            cur.status, cur.feedback, cur.checked_on, cur.marked_by_id = status, fb, today, user_id
            n += 1
    db.flush()
    return n


def diary_items(db, campus_id: int, section_id: int, on: date) -> list[Homework]:
    """Everything a section's diary shows for a day: items given that day, plus plans and holiday
    homework that run through it."""
    rows = db.scalars(select(Homework).where(Homework.campus_id == campus_id, Homework.section_id == section_id,
                                             Homework.assigned_on <= on).order_by(Homework.kind, Homework.id))
    out = []
    for h in rows:
        if h.assigned_on == on:
            out.append(h)
        elif h.kind in ("weekly_plan", "monthly_plan", "holiday") and h.due_date and h.due_date >= on:
            out.append(h)
    return out


def send_diary(db, campus_id: int, section: Section, session_id: int, on: date, user_id: int,
               school_name: str) -> int:
    from app.services.messaging import queue_for_student_guardians
    items = [h for h in diary_items(db, campus_id, section.id, on) if h.assigned_on == on]
    if not items:
        raise HTTPException(422, "Nothing in the diary for this day")
    names = {s.id: s.name for s in db.scalars(select(Subject).where(
        Subject.id.in_({h.subject_id for h in items if h.subject_id})))}
    text = "; ".join(f"{names.get(h.subject_id) or KIND_LABELS[h.kind]}: {h.title}" for h in items)
    n = 0
    for _, st in roster(db, section.id, session_id):
        n += queue_for_student_guardians(
            db, st, "homework_diary",
            {"student_name": st.full_name, "class_name": section.label, "date": on.strftime("%d-%m-%Y"),
             "items": text, "school_name": school_name},
            dedupe=f"diary:{section.id}:{on.isoformat()}:{st.id}", user_id=user_id,
            related_type="section", related_id=section.id)
    for h in items:
        h.notified_at = datetime.now(UTC)
    db.flush()
    return n


def student_summary(db, student: Student, session_id: int) -> dict:
    """Homework record of one student: submissions by status."""
    rows = db.execute(select(HomeworkSubmission.status).join(Homework, Homework.id == HomeworkSubmission.homework_id)
                      .where(HomeworkSubmission.student_id == student.id, Homework.session_id == session_id)).all()
    out = {s: 0 for s in SUBMISSION_STATUSES}
    for (s,) in rows:
        out[s] += 1
    return out
