"""Outbound message queue (SMS / WhatsApp / email) and reusable templates.

Messages are queued first and dispatched by a worker; when the school is offline
they stay queued and are retried when connectivity returns.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import CampusMixin, IdMixin, TimestampMixin

CHANNELS = ("sms", "whatsapp", "email")


class MessageTemplate(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "message_templates"
    __table_args__ = (UniqueConstraint("campus_id", "code", "language"),)
    code: Mapped[str] = mapped_column(String(40))  # absence_alert, fee_reminder, ...
    language: Mapped[str] = mapped_column(String(5), default="en")
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)  # uses {placeholders}
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class OutboxMessage(IdMixin, TimestampMixin, CampusMixin, Base):
    __tablename__ = "outbox_messages"
    channel: Mapped[str] = mapped_column(String(10), index=True)
    recipient: Mapped[str] = mapped_column(String(120))
    recipient_name: Mapped[str | None] = mapped_column(String(150))
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    template_code: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)
    # queued | sending | sent | failed | cancelled
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(300))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_ref: Mapped[str | None] = mapped_column(String(120))  # id returned by the gateway
    related_type: Mapped[str | None] = mapped_column(String(40))
    related_id: Mapped[int | None] = mapped_column(Integer)
    dedupe_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
