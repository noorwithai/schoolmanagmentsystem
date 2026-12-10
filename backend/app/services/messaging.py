"""Queue messages for parents/staff, honouring consent and de-duplication."""
from __future__ import annotations

from string import Formatter

from sqlalchemy import select

from app.models import Guardian, MessageTemplate, OutboxMessage, Student, StudentGuardian

DEFAULT_TEMPLATES: dict[tuple[str, str], tuple[str, str]] = {
    ("absence_alert", "en"): (
        "Absence alert",
        "Dear Parent, {student_name} ({class_name}) was marked {status} on {date}. - {school_name}",
    ),
    ("absence_alert", "ur"): (
        "غیر حاضری کی اطلاع",
        "محترم والدین، {student_name} ({class_name}) مورخہ {date} کو {status} تھے۔ - {school_name}",
    ),
    ("fee_reminder", "en"): (
        "Fee reminder",
        "Dear Parent, fee of PKR {amount} for {student_name} is due on {due_date}. "
        "Voucher: {invoice_no}. - {school_name}",
    ),
    ("fee_reminder", "ur"): (
        "فیس کی یاد دہانی",
        "محترم والدین، {student_name} کی فیس {amount} روپے {due_date} تک واجب الادا ہے۔ "
        "واؤچر: {invoice_no} - {school_name}",
    ),
    ("result_published", "en"): (
        "Result announced",
        "Dear Parent, {exam_name} result of {student_name} ({class_name}): {percentage}%, grade "
        "{grade}, {result}{position}. - {school_name}",
    ),
    ("result_published", "ur"): (
        "نتیجے کا اعلان",
        "محترم والدین، {student_name} ({class_name}) کا {exam_name} کا نتیجہ: {percentage}٪، گریڈ "
        "{grade}، {result}{position} - {school_name}",
    ),
    ("homework_diary", "en"): (
        "School diary",
        "Dear Parent, diary of {student_name} ({class_name}) for {date}: {items} - {school_name}",
    ),
    ("homework_diary", "ur"): (
        "اسکول ڈائری",
        "محترم والدین، {student_name} ({class_name}) کی {date} کی ڈائری: {items} - {school_name}",
    ),
    ("library_overdue", "en"): (
        "Library book overdue",
        "Dear Parent, {student_name} has not returned the library book \"{book_title}\" due on {due_date} "
        "({days} day(s) late, fine so far PKR {fine}). Please return it. - {school_name}",
    ),
    ("library_overdue", "ur"): (
        "لائبریری کتاب کی واپسی",
        "محترم والدین، {student_name} نے لائبریری کی کتاب \"{book_title}\" مقررہ تاریخ {due_date} تک واپس نہیں کی "
        "({days} دن تاخیر، جرمانہ {fine} روپے)۔ براہ کرم واپس کروائیں۔ - {school_name}",
    ),
    ("announcement", "en"): ("School announcement", "{message} - {school_name}"),
    ("announcement", "ur"): ("اسکول اعلان", "{message} - {school_name}"),
    ("fee_receipt", "en"): (
        "Fee received",
        "Received PKR {amount} for {student_name}. Receipt {receipt_no}. Balance PKR {balance}. "
        "- {school_name}",
    ),
}


class _SafeDict(dict):
    def __missing__(self, key):  # leave unknown placeholders visible instead of crashing
        return "{" + key + "}"


def render(db, campus_id: int, code: str, language: str, values: dict) -> tuple[str, str]:
    tpl = db.scalar(select(MessageTemplate).where(
        MessageTemplate.campus_id == campus_id, MessageTemplate.code == code,
        MessageTemplate.language == language, MessageTemplate.is_active.is_(True)))
    title, body = (tpl.title, tpl.body) if tpl else DEFAULT_TEMPLATES.get(
        (code, language), DEFAULT_TEMPLATES.get((code, "en"), (code, "")))
    return title, render_text(body, values)


def render_text(body: str, values: dict) -> str:
    """Fill {name} placeholders; attribute/index access is never allowed, unknown names stay visible."""
    try:
        parts = list(Formatter().parse(body))
    except ValueError:  # unbalanced braces: send the text as written
        return body
    safe = "".join(lit.replace("{", "{{").replace("}", "}}") + ("{" + f + "}" if f and f.isidentifier() else "")
                   for lit, f, _, _ in parts)
    return safe.format_map(_SafeDict(values))


def student_targets(db, student: Student, channel: str = "auto") -> list[tuple[str, str, str]]:
    """(channel, recipient, name) for a student's guardians, honouring consent.

    auto: WhatsApp where the guardian agreed to it, otherwise SMS where they agreed to SMS;
    the admission-form parent phone is used only when no guardian can be reached."""
    links = db.scalars(select(StudentGuardian).where(StudentGuardian.student_id == student.id)).all()
    out: list[tuple[str, str, str]] = []
    for link in links:
        g: Guardian = link.guardian
        wa = g.whatsapp and g.whatsapp_consent
        sms = g.phone and g.sms_consent
        if channel == "email":
            if g.email:
                out.append(("email", g.email, g.full_name))
        elif channel == "whatsapp":
            if wa:
                out.append(("whatsapp", g.whatsapp, g.full_name))
        elif channel == "sms":
            if sms:
                out.append(("sms", g.phone, g.full_name))
        elif wa:
            out.append(("whatsapp", g.whatsapp, g.full_name))
        elif sms:
            out.append(("sms", g.phone, g.full_name))
    if not out and channel in ("auto", "sms") and student.parent_phone:
        out.append(("sms", student.parent_phone, student.father_name))
    seen, unique = set(), []
    for t in out:
        if (t[0], t[1]) not in seen:
            seen.add((t[0], t[1]))
            unique.append(t)
    return unique


def queue_for_student_guardians(db, student: Student, code: str, values: dict, *,
                                dedupe: str | None, user_id: int | None, language: str = "en",
                                related_type: str | None = None, related_id: int | None = None) -> int:
    """Queue SMS (and WhatsApp where the guardian consented). Returns messages queued."""
    targets = student_targets(db, student, "auto")
    count = 0
    title, body = render(db, student.campus_id, code, language, values)
    for channel, recipient, name in targets:
        key = f"{dedupe}:{channel}:{recipient}" if dedupe else None
        if key and db.scalar(select(OutboxMessage.id).where(OutboxMessage.dedupe_key == key)):
            continue
        db.add(OutboxMessage(campus_id=student.campus_id, channel=channel, recipient=recipient,
                             recipient_name=name, subject=title, body=body, template_code=code,
                             related_type=related_type, related_id=related_id, dedupe_key=key,
                             created_by_id=user_id))
        count += 1
    return count
