# @Moxin1044 2026-12-14
"""站内信路由：收件箱列表、未读数、标记已读。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import InboxMessage
from ..services import inbox as inbox_service
from .system import CurrentUserDep

router = APIRouter(prefix="/inbox", tags=["inbox"])


@router.get("")
def list_inbox(
    ctx: CurrentUserDep,
    db: Session = Depends(get_db),
    unread: bool = Query(False, description="只看未读"),
    source: str = Query("", description="按来源过滤，如 run、notify"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict:
    rows = inbox_service.list_messages(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        unread_only=unread,
        source=source,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [inbox_service.serialize(m) for m in rows],
        "unread": inbox_service.unread_count(db, tenant_id=ctx.tenant_id, user_id=ctx.user_id),
        "limit": limit,
        "offset": offset,
    }


@router.get("/unread-count")
def unread_count(ctx: CurrentUserDep, db: Session = Depends(get_db)) -> dict:
    return {"unread": inbox_service.unread_count(db, tenant_id=ctx.tenant_id, user_id=ctx.user_id)}


@router.post("/{message_id}/read")
def read_one(message_id: str, ctx: CurrentUserDep, db: Session = Depends(get_db)) -> dict:
    ok = inbox_service.mark_read(
        db, tenant_id=ctx.tenant_id, message_id=message_id, user_id=ctx.user_id
    )
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="消息不存在")
    return {"ok": True}


@router.post("/read-all")
def read_all(ctx: CurrentUserDep, db: Session = Depends(get_db)) -> dict:
    count = inbox_service.mark_all_read(db, tenant_id=ctx.tenant_id, user_id=ctx.user_id)
    return {"ok": True, "marked": count}


@router.delete("/{message_id}")
def delete_one(message_id: str, ctx: CurrentUserDep, db: Session = Depends(get_db)) -> dict:
    msg = db.scalar(
        select(InboxMessage).where(
            InboxMessage.id == message_id,
            InboxMessage.tenant_id == ctx.tenant_id,
        )
    )
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="消息不存在")
    db.delete(msg)
    db.commit()
    return {"ok": True}
