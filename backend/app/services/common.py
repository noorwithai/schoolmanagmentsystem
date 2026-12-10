"""Shared helpers: audit logging, sequence counters, pagination, diffs."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, Counter


def _jsonable(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def audit(
    db: Session,
    *,
    user_id: int | None,
    campus_id: int | None,
    action: str,
    entity_type: str,
    entity_id: Any = None,
    summary: str | None = None,
    changes: dict | None = None,
    ip: str | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            campus_id=campus_id,
            action=action,
            entity_type=entity_type,
            entity_id=None if entity_id is None else str(entity_id),
            summary=summary[:300] if summary else None,
            changes={k: _jsonable(v) for k, v in (changes or {}).items()} or None,
            ip_address=ip,
        )
    )


def audit_ctx(ctx, action: str, entity_type: str, entity_id: Any = None,
              summary: str | None = None, changes: dict | None = None) -> None:
    audit(ctx.db, user_id=ctx.user.id, campus_id=ctx.campus_id, action=action,
          entity_type=entity_type, entity_id=entity_id, summary=summary, changes=changes, ip=ctx.ip)


def apply_changes(obj: Any, data: dict) -> dict:
    """Set attributes on obj; return {field: [old, new]} for changed fields."""
    diff: dict = {}
    for k, v in data.items():
        old = getattr(obj, k)
        if old != v:
            diff[k] = [_jsonable(old), _jsonable(v)]
            setattr(obj, k, v)
    return diff


def next_number(db: Session, campus_id: int, key: str) -> int:
    """Atomically increment and return a per-campus counter.

    On PostgreSQL the row is locked with SELECT ... FOR UPDATE; SQLite serialises
    writers at the database level so the same code is safe there.
    """
    row = db.scalar(
        select(Counter).where(Counter.campus_id == campus_id, Counter.key == key).with_for_update()
    )
    if row is None:
        row = Counter(campus_id=campus_id, key=key, value=0)
        db.add(row)
        db.flush()
    row.value += 1
    db.flush()
    return row.value


def paginate(db: Session, stmt: Select, page: int, page_size: int) -> tuple[list, int]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 500)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = list(db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).unique())
    return rows, total
