# @Moxin1044 2026-12-14
"""站内信：写入、查询、已读。

设计上复用现有 Notification 的历史记录思路，但站内信是给人看的收件箱，
不是发送通道日志：同一条消息只存一份，按租户隔离，user_id 为空即广播。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import InboxMessage

LEVELS = {"info", "success", "warning", "error"}


def push(
    db: Session,
    *,
    tenant_id: str,
    title: str,
    body: str = "",
    link: str = "",
    level: str = "info",
    source: str = "",
    user_id: str = "",
    payload: dict[str, Any] | None = None,
    commit: bool = True,
) -> InboxMessage:
    """写一条站内信。level 非法时退回 info，避免脏数据进库。"""
    msg = InboxMessage(
        tenant_id=tenant_id,
        user_id=user_id or "",
        level=level if level in LEVELS else "info",
        title=(title or "")[:200],
        body=body or "",
        link=link or "",
        source=source or "",
        payload=payload or {},
    )
    db.add(msg)
    if commit:
        db.commit()
    else:
        db.flush()
    return msg


def _visible(tenant_id: str, user_id: str):
    """租户广播 + 点名给本人。"""
    return or_(
        InboxMessage.user_id == "",
        InboxMessage.user_id == user_id,
    )


def list_messages(
    db: Session,
    *,
    tenant_id: str,
    user_id: str = "",
    unread_only: bool = False,
    source: str = "",
    limit: int = 50,
    offset: int = 0,
) -> list[InboxMessage]:
    stmt = select(InboxMessage).where(
        InboxMessage.tenant_id == tenant_id,
        _visible(tenant_id, user_id),
    )
    if unread_only:
        stmt = stmt.where(InboxMessage.read_at.is_(None))
    if source:
        stmt = stmt.where(InboxMessage.source == source)
    stmt = stmt.order_by(InboxMessage.created_at.desc()).limit(max(1, min(limit, 200))).offset(max(0, offset))
    return list(db.execute(stmt).scalars().all())


def unread_count(db: Session, *, tenant_id: str, user_id: str = "") -> int:
    stmt = select(func.count(InboxMessage.id)).where(
        InboxMessage.tenant_id == tenant_id,
        _visible(tenant_id, user_id),
        InboxMessage.read_at.is_(None),
    )
    return int(db.execute(stmt).scalar() or 0)


def mark_read(db: Session, *, tenant_id: str, message_id: str, user_id: str = "") -> bool:
    msg = db.scalar(
        select(InboxMessage).where(
            InboxMessage.id == message_id,
            InboxMessage.tenant_id == tenant_id,
            _visible(tenant_id, user_id),
        )
    )
    if msg is None:
        return False
    if msg.read_at is None:
        msg.read_at = datetime.utcnow()
        db.commit()
    return True


def mark_all_read(db: Session, *, tenant_id: str, user_id: str = "") -> int:
    rows = list(
        db.execute(
            select(InboxMessage).where(
                InboxMessage.tenant_id == tenant_id,
                _visible(tenant_id, user_id),
                InboxMessage.read_at.is_(None),
            )
        ).scalars().all()
    )
    now = datetime.utcnow()
    for msg in rows:
        msg.read_at = now
    if rows:
        db.commit()
    return len(rows)


def serialize(msg: InboxMessage) -> dict[str, Any]:
    return {
        "id": msg.id,
        "level": msg.level,
        "title": msg.title,
        "body": msg.body,
        "link": msg.link,
        "source": msg.source,
        "payload": msg.payload or {},
        "read": msg.read_at is not None,
        "read_at": msg.read_at.isoformat() if msg.read_at else None,
        "created_at": msg.created_at.isoformat() if msg.created_at else None,
        "user_id": msg.user_id,
    }
