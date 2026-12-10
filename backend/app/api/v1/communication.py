"""Communication centre: outbox (queued / sent / failed messages), compose & broadcast to parents
or staff, message templates (English / Urdu), provider settings and the dispatcher."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from string import Formatter

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select

from app.api.deps import Ctx, require
from app.models import Employee, Enrollment, MessageTemplate, OutboxMessage, SchoolProfile, Section, Student
from app.models.communication import CHANNELS
from app.models.transport import TransportAssignment
from app.services import dispatcher, export, messaging
from app.services.common import audit_ctx, paginate
from app.services.pdf import _profile
from app.services.students import active_enrollment

router = APIRouter(prefix="/communication", tags=["communication"])
MAX_BROADCAST = 3000
STUDENT_FIELDS = {"student_name", "father_name", "class_name", "admission_no", "school_name", "message"}
STAFF_FIELDS = {"name", "designation", "school_name", "message"}


def _fields(text: str) -> set[str]:
    try:
        return {f for _, f, _, _ in Formatter().parse(text) if f is not None}
    except ValueError:
        raise HTTPException(422, "Unbalanced { } in the message") from None


# ---------------------------------------------------------------- summary & outbox
@router.get("/summary")
def summary(ctx: Ctx = Depends(require("communication.view"))):
    rows = ctx.db.execute(select(OutboxMessage.channel, OutboxMessage.status, func.count()).where(
        OutboxMessage.campus_id == ctx.campus_id).group_by(OutboxMessage.channel, OutboxMessage.status)).all()
    by_status: dict[str, int] = {}
    by_channel: dict[str, dict[str, int]] = {}
    for ch, st, n in rows:
        by_status[st] = by_status.get(st, 0) + n
        by_channel.setdefault(ch, {})[st] = n
    cfg = dispatcher.settings(ctx.db, ctx.campus_id)
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    sent_today = ctx.db.scalar(select(func.count()).select_from(OutboxMessage).where(
        OutboxMessage.campus_id == ctx.campus_id, OutboxMessage.status == "sent", OutboxMessage.sent_at >= today))
    return {"by_status": by_status, "by_channel": by_channel, "sent_today": sent_today or 0,
            "dispatch_enabled": cfg["enabled"],
            "configured": {ch: dispatcher.configured(cfg, ch) for ch in CHANNELS}}


def _msg_out(m: OutboxMessage) -> dict:
    return {"id": m.id, "channel": m.channel, "recipient": m.recipient, "recipient_name": m.recipient_name,
            "subject": m.subject, "body": m.body, "template_code": m.template_code, "status": m.status,
            "attempts": m.attempts, "last_error": m.last_error, "next_attempt_at": m.next_attempt_at,
            "sent_at": m.sent_at, "created_at": m.created_at, "related_type": m.related_type,
            "provider_ref": m.provider_ref}


def _filtered(ctx: Ctx, status: str | None, channel: str | None, q: str | None, template: str | None):
    stmt = select(OutboxMessage).where(OutboxMessage.campus_id == ctx.campus_id)
    if status:
        stmt = stmt.where(OutboxMessage.status == status)
    if channel:
        stmt = stmt.where(OutboxMessage.channel == channel)
    if template:
        stmt = stmt.where(OutboxMessage.template_code == template)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(OutboxMessage.recipient.ilike(like), OutboxMessage.recipient_name.ilike(like),
                              OutboxMessage.body.ilike(like)))
    return stmt


@router.get("/outbox")
def outbox(status: str | None = None, channel: str | None = None, q: str | None = None, template: str | None = None,
           page: int = 1, page_size: int = 50, ctx: Ctx = Depends(require("communication.view"))):
    rows, total = paginate(ctx.db, _filtered(ctx, status, channel, q, template).order_by(OutboxMessage.id.desc()),
                           page, page_size)
    return {"items": [_msg_out(m) for m in rows], "total": total}


class BulkIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)
    action: str = Field(pattern=r"^(retry|cancel|mark_sent)$")


@router.post("/outbox/bulk")
def bulk(body: BulkIn, ctx: Ctx = Depends(require("communication.create"))):
    if body.action == "mark_sent" and not ctx.has("communication.approve"):
        raise HTTPException(403, "Marking messages as sent needs communication approval rights")
    allowed = {"retry": ("failed", "cancelled"), "cancel": ("queued", "failed"), "mark_sent": ("queued", "failed")}[body.action]
    rows = ctx.db.scalars(select(OutboxMessage).where(OutboxMessage.campus_id == ctx.campus_id,
                                                      OutboxMessage.id.in_(body.ids),
                                                      OutboxMessage.status.in_(allowed)).with_for_update()).all()
    now = datetime.now(UTC)
    for m in rows:
        if body.action == "retry":
            m.status, m.attempts, m.next_attempt_at, m.last_error = "queued", 0, None, None
        elif body.action == "cancel":
            m.status, m.next_attempt_at = "cancelled", None
        else:
            m.status, m.sent_at, m.next_attempt_at, m.last_error = "sent", now, None, "Sent outside the app"
    audit_ctx(ctx, "update", "outbox_message", None, f"{body.action.replace('_', ' ')}: {len(rows)} message(s)")
    ctx.db.commit()
    return {"changed": len(rows), "skipped": len(set(body.ids)) - len(rows)}


@router.get("/outbox/export.xlsx")
def export_outbox(status: str = "queued", channel: str | None = "sms",
                  ctx: Ctx = Depends(require("communication.view"))):
    rows = ctx.db.scalars(_filtered(ctx, status, channel, None, None).order_by(OutboxMessage.id).limit(20000)).all()
    wb = export.workbook()
    export.add_sheet(wb, "Messages", ["Id", "Channel", "Number / address", "Name", "Message", "Type", "Queued at"],
                     [[m.id, m.channel, m.recipient, m.recipient_name, m.body, m.template_code,
                       m.created_at.replace(tzinfo=None) if m.created_at else None] for m in rows],
                     subtitle=f"{len(rows)} {status} message(s) · {date.today():%d-%m-%Y}. After sending them "
                              "from another program, mark them as sent in the outbox.")
    return export.xlsx_response(wb, f"messages-{status}.xlsx")


# ---------------------------------------------------------------- compose / broadcast
class AudienceIn(BaseModel):
    type: str = Field(pattern=r"^(all_students|classes|sections|route|students|staff|numbers)$")
    ids: list[int] = Field(default_factory=list, max_length=500)
    numbers: list[str] = Field(default_factory=list, max_length=500)
    staff_type: str | None = Field(default=None, pattern=r"^(teaching|non_teaching)$")


class ComposeIn(BaseModel):
    audience: AudienceIn
    channel: str = Field(default="auto", pattern=r"^(auto|sms|whatsapp|email)$")
    subject: str | None = Field(default=None, max_length=200)
    body: str = Field(min_length=3, max_length=2000)

    @model_validator(mode="after")
    def _check(self):
        a = self.audience
        if a.type in ("classes", "sections", "route", "students") and not a.ids:
            raise ValueError("Choose who receives the message")
        if a.type == "numbers":
            if not a.numbers:
                raise ValueError("Enter at least one number")
            if self.channel == "auto":
                self.channel = "sms"
        return self


def _student_ids(ctx: Ctx, a: AudienceIn) -> list[int]:
    sess = ctx.current_session()
    base = select(Enrollment.student_id).join(Student, Student.id == Enrollment.student_id).where(
        Student.campus_id == ctx.campus_id, Student.deleted_at.is_(None), Student.status == "active",
        Enrollment.session_id == sess.id, Enrollment.status == "active")
    allowed = ctx.allowed_section_ids()
    if a.type == "all_students":
        if allowed is not None:
            raise HTTPException(403, "Teachers can message only their own classes")
        stmt = base
    elif a.type == "sections":
        for sid in a.ids:
            ctx.ensure_section_access(sid)
        stmt = base.where(Enrollment.section_id.in_(a.ids))
    elif a.type == "classes":
        stmt = base.join(Section, Section.id == Enrollment.section_id).where(Section.class_id.in_(a.ids))
        if allowed is not None:
            stmt = stmt.where(Enrollment.section_id.in_(allowed or {0}))
    elif a.type == "route":
        stmt = base.where(Enrollment.student_id.in_(select(TransportAssignment.student_id).where(
            TransportAssignment.route_id.in_(a.ids), TransportAssignment.status == "active")))
        if allowed is not None:
            stmt = stmt.where(Enrollment.section_id.in_(allowed or {0}))
    else:  # individual students
        for sid in a.ids:
            ctx.get_student(sid)
        stmt = base.where(Enrollment.student_id.in_(a.ids))
    return sorted(set(ctx.db.scalars(stmt)))


def _plan(ctx: Ctx, body: ComposeIn) -> list[dict]:
    """Every message the compose request would queue (recipient, channel, rendered text)."""
    prof, _ = _profile(ctx.db, ctx.campus_id)
    school = prof.school_name if prof else ""
    fields = _fields(body.body)
    a = body.audience
    out: list[dict] = []
    if a.type == "staff":
        unknown = fields - STAFF_FIELDS
        if unknown:
            raise HTTPException(422, f"Unknown placeholder(s) for staff: {', '.join(sorted(unknown))}")
        stmt = select(Employee).where(Employee.campus_id == ctx.campus_id, Employee.deleted_at.is_(None),
                                      Employee.status == "active")
        if a.staff_type:
            stmt = stmt.where(Employee.employee_type == a.staff_type)
        if a.ids:
            stmt = stmt.where(Employee.id.in_(a.ids))
        for e in ctx.db.scalars(stmt.order_by(Employee.full_name)):
            addr = e.email if body.channel == "email" else e.phone
            if not addr:
                continue
            ch = "email" if body.channel == "email" else ("whatsapp" if body.channel == "whatsapp" else "sms")
            text = messaging.render_text(body.body, {"name": e.full_name, "designation": e.designation, "school_name": school})
            out.append({"channel": ch, "recipient": addr, "name": e.full_name, "body": text, "key": f"e{e.id}"})
        return out
    if a.type == "numbers":
        if fields - {"school_name"}:
            raise HTTPException(422, "Only {school_name} can be used when sending to typed numbers")
        for n in dict.fromkeys(x.strip() for x in a.numbers if x.strip()):
            if body.channel == "email":
                if "@" not in n:
                    raise HTTPException(422, f"'{n}' is not an email address")
            elif not (7 <= len("".join(c for c in n if c.isdigit())) <= 15):
                raise HTTPException(422, f"'{n}' is not a phone number")
            out.append({"channel": body.channel, "recipient": n, "name": None,
                        "body": messaging.render_text(body.body, {"school_name": school}), "key": n})
        return out
    unknown = fields - STUDENT_FIELDS
    if unknown:
        raise HTTPException(422, f"Unknown placeholder(s): {', '.join(sorted(unknown))}")
    personal = bool(fields & {"student_name", "father_name", "class_name", "admission_no"})
    sections = {}
    for sid in _student_ids(ctx, a):
        st = ctx.db.get(Student, sid)
        enr = active_enrollment(st)
        if enr.section_id not in sections:
            sections[enr.section_id] = ctx.db.get(Section, enr.section_id).label
        text = messaging.render_text(body.body, {"student_name": st.full_name, "father_name": st.father_name,
                                                 "class_name": sections[enr.section_id],
                                                 "admission_no": st.admission_no, "school_name": school})
        for ch, rcpt, name in messaging.student_targets(ctx.db, st, body.channel):
            # a parent of three children gets one copy of a general notice, three of a personal one
            out.append({"channel": ch, "recipient": rcpt, "name": name, "body": text,
                        "key": f"s{st.id}" if personal else "", "student_id": st.id})
    seen, unique = set(), []
    for m in out:
        k = (m["channel"], m["recipient"], m["key"])
        if k not in seen:
            seen.add(k)
            unique.append(m)
    return unique


@router.post("/compose/preview")
def preview(body: ComposeIn, ctx: Ctx = Depends(require("communication.create"))):
    plan = _plan(ctx, body)
    by_channel: dict[str, int] = {}
    for m in plan:
        by_channel[m["channel"]] = by_channel.get(m["channel"], 0) + 1
    cfg = dispatcher.settings(ctx.db, ctx.campus_id)
    return {"count": len(plan), "by_channel": by_channel, "too_many": len(plan) > MAX_BROADCAST,
            "samples": [{k: m[k] for k in ("channel", "recipient", "name", "body")} for m in plan[:5]],
            "unconfigured": sorted({m["channel"] for m in plan if not dispatcher.configured(cfg, m["channel"])}),
            "longest": max((len(m["body"]) for m in plan), default=0)}


@router.post("/compose", status_code=201)
def compose(body: ComposeIn, ctx: Ctx = Depends(require("communication.create"))):
    if body.audience.type in ("all_students", "staff") and not ctx.has("communication.approve"):
        raise HTTPException(403, "Messages to the whole school or all staff need communication approval rights")
    plan = _plan(ctx, body)
    if not plan:
        raise HTTPException(422, "Nobody in this audience can be reached on the chosen channel")
    if len(plan) > MAX_BROADCAST:
        raise HTTPException(422, f"{len(plan)} messages is more than the limit of {MAX_BROADCAST}; send to fewer people")
    batch = uuid.uuid4().hex[:12]
    for m in plan:
        ctx.db.add(OutboxMessage(campus_id=ctx.campus_id, channel=m["channel"], recipient=m["recipient"],
                                 recipient_name=m["name"], subject=body.subject or None, body=m["body"],
                                 template_code="announcement", status="queued", related_type="broadcast",
                                 related_id=m.get("student_id"), created_by_id=ctx.user.id,
                                 dedupe_key=f"bc:{batch}:{m['channel']}:{m['recipient']}:{m['key']}"[:120]))
    audit_ctx(ctx, "notify", "broadcast", batch, f"Queued {len(plan)} message(s) to {body.audience.type}: {body.body[:120]}")
    ctx.db.commit()
    return {"queued": len(plan), "batch": batch}


# ---------------------------------------------------------------- templates
@router.get("/templates")
def templates(ctx: Ctx = Depends(require("communication.view"))):
    custom = {(t.code, t.language): t for t in ctx.db.scalars(select(MessageTemplate).where(
        MessageTemplate.campus_id == ctx.campus_id))}
    keys = sorted(set(messaging.DEFAULT_TEMPLATES) | set(custom))
    out = []
    for code, lang in keys:
        d = messaging.DEFAULT_TEMPLATES.get((code, lang))
        t = custom.get((code, lang))
        out.append({"code": code, "language": lang, "title": t.title if t else d[0], "body": t.body if t else d[1],
                    "is_active": t.is_active if t else True, "is_custom": t is not None,
                    "default_body": d[1] if d else None, "fields": sorted(_fields(d[1] if d else t.body))})
    return out


class TemplateIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    body: str = Field(min_length=3, max_length=2000)
    is_active: bool = True


@router.put("/templates/{code}/{language}")
def save_template(code: str, language: str, body: TemplateIn, ctx: Ctx = Depends(require("communication.approve"))):
    if language not in ("en", "ur"):
        raise HTTPException(422, "Language must be en or ur")
    d = messaging.DEFAULT_TEMPLATES.get((code, language)) or messaging.DEFAULT_TEMPLATES.get((code, "en"))
    if d is None:
        raise HTTPException(404, "Unknown message type")
    allowed = _fields(d[1]) | {"school_name"}
    unknown = _fields(body.body) - allowed
    if unknown:
        raise HTTPException(422, f"Unknown placeholder(s): {', '.join(sorted(unknown))}. Available: "
                            + ", ".join("{" + f + "}" for f in sorted(allowed)))
    t = ctx.db.scalar(select(MessageTemplate).where(MessageTemplate.campus_id == ctx.campus_id,
                                                    MessageTemplate.code == code, MessageTemplate.language == language))
    if t is None:
        t = MessageTemplate(campus_id=ctx.campus_id, code=code, language=language)
        ctx.db.add(t)
    t.title, t.body, t.is_active = body.title.strip(), body.body.strip(), body.is_active
    ctx.db.flush()
    audit_ctx(ctx, "update", "message_template", t.id, f"Template {code} ({language})")
    ctx.db.commit()
    return {"ok": True}


@router.delete("/templates/{code}/{language}", status_code=204)
def reset_template(code: str, language: str, ctx: Ctx = Depends(require("communication.approve"))):
    t = ctx.db.scalar(select(MessageTemplate).where(MessageTemplate.campus_id == ctx.campus_id,
                                                    MessageTemplate.code == code, MessageTemplate.language == language))
    if t is not None:
        ctx.db.delete(t)
        audit_ctx(ctx, "delete", "message_template", t.id, f"Template {code} ({language}) reset to default")
        ctx.db.commit()


# ---------------------------------------------------------------- settings & dispatch
@router.get("/settings")
def get_settings_(ctx: Ctx = Depends(require("communication.approve"))):
    return dispatcher.public_settings(dispatcher.settings(ctx.db, ctx.campus_id))


class SmsIn(BaseModel):
    provider: str = Field(pattern=r"^(none|http)$")
    method: str = Field(default="GET", pattern=r"^(GET|POST)$")
    url: str = Field(default="", max_length=500)
    body: str = Field(default="", max_length=2000)
    body_format: str = Field(default="json", pattern=r"^(json|form)$")
    auth_header: str | None = Field(default=None, max_length=500)
    success_text: str = Field(default="", max_length=100)
    country_code: str = Field(default="92", pattern=r"^\d{0,4}$")

    @model_validator(mode="after")
    def _check(self):
        if self.provider == "http":
            if not self.url.startswith(("http://", "https://")):
                raise ValueError("The gateway address must start with http:// or https://")
            text = self.url + self.body
            if "{message}" not in text or ("{to}" not in text and "{to_local}" not in text):
                raise ValueError("The address or body must contain {message} and {to} (or {to_local})")
        return self


class WhatsappIn(BaseModel):
    provider: str = Field(pattern=r"^(none|meta)$")
    phone_number_id: str = Field(default="", pattern=r"^\d{0,30}$")
    access_token: str | None = Field(default=None, max_length=1000)
    api_version: str = Field(default="v21.0", pattern=r"^v\d{1,3}\.\d$")
    country_code: str = Field(default="92", pattern=r"^\d{0,4}$")


class EmailIn(BaseModel):
    provider: str = Field(pattern=r"^(none|smtp)$")
    host: str = Field(default="", max_length=200)
    port: int = Field(default=587, ge=1, le=65535)
    security: str = Field(default="starttls", pattern=r"^(starttls|ssl|none)$")
    username: str = Field(default="", max_length=200)
    password: str | None = Field(default=None, max_length=300)
    from_address: str = Field(default="", max_length=200)
    from_name: str = Field(default="", max_length=120)


class SettingsIn(BaseModel):
    enabled: bool
    sms: SmsIn
    whatsapp: WhatsappIn
    email: EmailIn


@router.put("/settings")
def put_settings(body: SettingsIn, ctx: Ctx = Depends(require("communication.approve"))):
    """Secrets (auth header, access token, password): null keeps the saved value, "" clears it."""
    old = dispatcher.settings(ctx.db, ctx.campus_id)
    new = {"enabled": body.enabled}
    for ch, secrets in dispatcher.SECRET_FIELDS.items():
        d = getattr(body, ch).model_dump()
        for f in secrets:
            if d[f] is None:
                d[f] = old[ch][f]
        new[ch] = d
    p = ctx.db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == ctx.campus_id))
    p.extra = {**(p.extra or {}), "messaging": new}
    changed = [ch for ch in ("sms", "whatsapp", "email") if old[ch] != new[ch]]
    audit_ctx(ctx, "update", "messaging_settings", None,
              f"Messaging {'on' if body.enabled else 'off'}; changed: {', '.join(changed) or 'nothing'}")
    ctx.db.commit()
    return dispatcher.public_settings(dispatcher.settings(ctx.db, ctx.campus_id))


class TestIn(BaseModel):
    channel: str = Field(pattern=r"^(sms|whatsapp|email)$")
    to: str = Field(min_length=5, max_length=120)


@router.post("/settings/test")
def test_send(body: TestIn, ctx: Ctx = Depends(require("communication.approve"))):
    cfg = dispatcher.settings(ctx.db, ctx.campus_id)
    if not dispatcher.configured(cfg, body.channel):
        raise HTTPException(422, f"{body.channel.upper()} is not set up yet; save the settings first")
    prof, _ = _profile(ctx.db, ctx.campus_id)
    text = f"Test message from {prof.school_name if prof else 'the school'} management system."
    m = OutboxMessage(campus_id=ctx.campus_id, channel=body.channel, recipient=body.to.strip(), subject="Test message",
                      body=text)
    try:
        ref = dispatcher.default_send(cfg, m)
    except dispatcher.SendError as e:
        audit_ctx(ctx, "notify", "messaging_settings", None, f"Test {body.channel} to {body.to} failed")
        ctx.db.commit()
        return {"ok": False, "error": str(e)}
    audit_ctx(ctx, "notify", "messaging_settings", None, f"Test {body.channel} sent to {body.to}")
    ctx.db.commit()
    return {"ok": True, "provider_ref": ref}


@router.post("/dispatch")
def dispatch_now(ctx: Ctx = Depends(require("communication.approve"))):
    r = dispatcher.dispatch_campus(ctx.db, ctx.campus_id, force=True)
    audit_ctx(ctx, "notify", "outbox_message", None,
              f"Dispatched now: {r['sent']} sent, {r['retry']} to retry, {r['failed']} failed")
    ctx.db.commit()
    return r
