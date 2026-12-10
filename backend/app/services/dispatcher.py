"""Message dispatcher: sends queued outbox messages through the providers a campus configured.

Providers (configured per campus in *Communication → Settings*):
* SMS – any HTTP gateway (GET or POST, JSON or form body) with {to}, {to_local} and {message}
  placeholders; covers local Pakistani bulk-SMS gateways and GSM-modem HTTP bridges.
* WhatsApp – Meta WhatsApp Business Cloud API (text messages).
* Email – SMTP (STARTTLS, SSL or plain).

A channel with no provider is left alone: its messages stay queued (nothing leaves the school)
and can be exported for a bulk-SMS program instead. Each message is claimed by switching it to
``sending`` in one UPDATE, so it is never sent twice even if two dispatchers run. Failures are
retried with back-off (1, 5, 15, 60 minutes); after the fifth failed attempt it is marked failed.
"""
from __future__ import annotations

import json
import logging
import re
import smtplib
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr

from sqlalchemy import select, update

from app.models import Campus, OutboxMessage, SchoolProfile

log = logging.getLogger("sms.dispatcher")

MAX_ATTEMPTS = 5
BACKOFF_MINUTES = (1, 5, 15, 60)
STALE_SENDING = timedelta(minutes=10)
BATCH = 30
SECRET_FIELDS = {"sms": ("auth_header",), "whatsapp": ("access_token",), "email": ("password",)}
DEFAULT_SETTINGS = {
    "enabled": False,
    "sms": {"provider": "none", "method": "GET", "url": "", "body": "", "body_format": "json",
            "auth_header": "", "success_text": "", "country_code": "92"},
    "whatsapp": {"provider": "none", "phone_number_id": "", "access_token": "", "api_version": "v21.0",
                 "country_code": "92"},
    "email": {"provider": "none", "host": "", "port": 587, "security": "starttls", "username": "",
              "password": "", "from_address": "", "from_name": ""},
}


class SendError(Exception):
    pass


# ---------------------------------------------------------------- settings
def settings(db, campus_id: int) -> dict:
    p = db.scalar(select(SchoolProfile).where(SchoolProfile.campus_id == campus_id))
    saved = ((p.extra or {}).get("messaging") or {}) if p else {}
    out = {"enabled": bool(saved.get("enabled", False))}
    for ch in ("sms", "whatsapp", "email"):
        out[ch] = {**DEFAULT_SETTINGS[ch], **{k: v for k, v in (saved.get(ch) or {}).items() if k in DEFAULT_SETTINGS[ch]}}
    return out


def public_settings(cfg: dict) -> dict:
    """Settings for the screen: secrets are never sent back, only whether they are set."""
    out = {"enabled": cfg["enabled"]}
    for ch, secrets in SECRET_FIELDS.items():
        d = dict(cfg[ch])
        for f in secrets:
            d[f"{f}_set"] = bool(d.pop(f))
        out[ch] = d
    return out


def configured(cfg: dict, channel: str) -> bool:
    c = cfg[channel]
    if channel == "sms":
        return c["provider"] == "http" and bool(c["url"])
    if channel == "whatsapp":
        return c["provider"] == "meta" and bool(c["phone_number_id"] and c["access_token"])
    return c["provider"] == "smtp" and bool(c["host"] and c["from_address"])


# ---------------------------------------------------------------- senders
def international(number: str, country_code: str) -> str:
    """0300-1234567 -> 923001234567 (digits only, no plus)."""
    d = re.sub(r"\D", "", number or "")
    if d.startswith("00"):
        d = d[2:]
    elif d.startswith("0") and country_code:
        d = country_code + d[1:]
    return d


def _http(req: urllib.request.Request, timeout: int = 20) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - admin-configured gateway
            return r.status, r.read(4000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = e.read(500).decode("utf-8", "replace") if e.fp else ""
        raise SendError(f"HTTP {e.code}: {body[:200]}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SendError(f"Could not reach the gateway: {getattr(e, 'reason', e)}") from None


def send_sms(c: dict, to: str, text: str) -> str | None:
    if not re.match(r"^https?://", c["url"] or ""):
        raise SendError("The SMS gateway address must start with http:// or https://")
    values = {"to": international(to, c["country_code"]), "to_local": re.sub(r"\D", "", to), "message": text}
    headers = {"User-Agent": "SchoolMS/1.0"}
    if c["auth_header"]:
        name, _, val = c["auth_header"].partition(":")
        if val:
            headers[name.strip()] = val.strip()
        else:
            headers["Authorization"] = c["auth_header"].strip()
    url = c["url"]
    for k, v in values.items():
        url = url.replace("{" + k + "}", urllib.parse.quote(v, safe=""))
    data = None
    if c["method"].upper() == "POST":
        body = c["body"] or ""
        if c["body_format"] == "form":
            for k, v in values.items():
                body = body.replace("{" + k + "}", urllib.parse.quote_plus(v))
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            for k, v in values.items():
                body = body.replace("{" + k + "}", json.dumps(v)[1:-1])
            headers["Content-Type"] = "application/json"
        data = body.encode("utf-8")
    status, text_out = _http(urllib.request.Request(url, data=data, headers=headers, method=c["method"].upper()))
    if c["success_text"] and c["success_text"].lower() not in text_out.lower():
        raise SendError(f"Gateway did not confirm: {text_out[:200]}")
    return text_out.strip()[:120] or None


def send_whatsapp(c: dict, to: str, text: str) -> str | None:
    url = f"https://graph.facebook.com/{c['api_version']}/{c['phone_number_id']}/messages"
    body = {"messaging_product": "whatsapp", "to": international(to, c["country_code"]), "type": "text",
            "text": {"preview_url": False, "body": text[:4096]}}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {c['access_token']}",
                                          "Content-Type": "application/json"})
    _, out = _http(req)
    try:
        return json.loads(out)["messages"][0]["id"]
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def send_email(c: dict, to: str, subject: str, text: str) -> str | None:
    msg = EmailMessage()
    msg["From"] = formataddr((c["from_name"] or "", c["from_address"]))
    msg["To"] = to
    msg["Subject"] = subject or "Message from school"
    msg.set_content(text)
    try:
        port = int(c["port"] or 587)
        if c["security"] == "ssl":
            server = smtplib.SMTP_SSL(c["host"], port, timeout=20, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(c["host"], port, timeout=20)
            if c["security"] == "starttls":
                server.starttls(context=ssl.create_default_context())
        with server:
            if c["username"]:
                server.login(c["username"], c["password"])
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise SendError(f"Email failed: {e}") from None
    return None


Sender = Callable[[dict, OutboxMessage], str | None]


def default_send(cfg: dict, m: OutboxMessage) -> str | None:
    if m.channel == "sms":
        return send_sms(cfg["sms"], m.recipient, m.body)
    if m.channel == "whatsapp":
        return send_whatsapp(cfg["whatsapp"], m.recipient, m.body)
    if m.channel == "email":
        return send_email(cfg["email"], m.recipient, m.subject or "", m.body)
    raise SendError(f"Unknown channel {m.channel}")


# ---------------------------------------------------------------- dispatch
def release_stale(db, now: datetime) -> int:
    r = db.execute(update(OutboxMessage).where(OutboxMessage.status == "sending",
                                               OutboxMessage.updated_at < now - STALE_SENDING)
                   .values(status="queued", updated_at=now))
    return r.rowcount or 0


def dispatch_campus(db, campus_id: int, now: datetime | None = None, send: Sender | None = None,
                    limit: int = BATCH, force: bool = False) -> dict:
    """Send up to `limit` due messages of one campus. Commits after every message."""
    now = now or datetime.now(UTC)
    cfg = settings(db, campus_id)
    result = {"sent": 0, "failed": 0, "retry": 0, "skipped_channels": []}
    if not (cfg["enabled"] or force):
        return result
    channels = [ch for ch in ("sms", "whatsapp", "email") if configured(cfg, ch) or send is not None]
    result["skipped_channels"] = [ch for ch in ("sms", "whatsapp", "email") if ch not in channels]
    if not channels:
        return result
    send = send or default_send
    ids = list(db.scalars(select(OutboxMessage.id).where(
        OutboxMessage.campus_id == campus_id, OutboxMessage.status == "queued", OutboxMessage.channel.in_(channels),
        (OutboxMessage.next_attempt_at.is_(None)) | (OutboxMessage.next_attempt_at <= now))
        .order_by(OutboxMessage.id).limit(limit)))
    for mid in ids:
        claimed = db.execute(update(OutboxMessage).where(OutboxMessage.id == mid, OutboxMessage.status == "queued")
                             .values(status="sending", updated_at=now)).rowcount
        db.commit()
        if not claimed:
            continue
        m = db.get(OutboxMessage, mid)
        db.refresh(m)
        try:
            ref = send(cfg, m)
        except SendError as e:
            err = str(e)
        except Exception as e:  # never let one bad message stop the queue
            log.exception("Dispatch of message %s failed", mid)
            err = f"Unexpected error: {type(e).__name__}"
        else:
            m.status, m.sent_at, m.provider_ref, m.last_error = "sent", now, ref, None
            m.attempts += 1
            db.commit()
            result["sent"] += 1
            continue
        m.attempts += 1
        m.last_error = err[:300]
        if m.attempts >= MAX_ATTEMPTS:
            m.status, m.next_attempt_at = "failed", None
            result["failed"] += 1
        else:
            m.status = "queued"
            m.next_attempt_at = now + timedelta(minutes=BACKOFF_MINUTES[min(m.attempts - 1, len(BACKOFF_MINUTES) - 1)])
            result["retry"] += 1
        db.commit()
    return result


def dispatch_all(session_factory, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    total = {"sent": 0, "failed": 0, "retry": 0}
    with session_factory() as db:
        release_stale(db, now)
        db.commit()
        for cid in list(db.scalars(select(Campus.id).where(Campus.is_active.is_(True)))):
            r = dispatch_campus(db, cid, now)
            for k in total:
                total[k] += r[k]
    return total


class Worker:
    """Background thread that runs the dispatcher every `interval` seconds."""

    def __init__(self, session_factory, interval: int = 30):
        self.session_factory = session_factory
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="message-dispatcher", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                r = dispatch_all(self.session_factory)
                if any(r.values()):
                    log.info("Messages: %(sent)s sent, %(retry)s to retry, %(failed)s failed", r)
            except Exception:
                log.exception("Message dispatcher tick failed")
