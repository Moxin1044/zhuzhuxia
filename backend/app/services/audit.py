"""审计日志：谁在何时对什么做了什么。"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..models import AuditLog


def write_audit(
    db: Session,
    *,
    tenant_id: str,
    user_id: str | None,
    action: str,
    resource_type: str = "",
    resource_id: str = "",
    detail: dict[str, Any] | None = None,
    actor: str = "",
    ip: str = "",
    user_agent: str = "",
    commit: bool = True,
) -> AuditLog:
    log = AuditLog(
        tenant_id=tenant_id,
        user_id=user_id,
        actor=actor,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        detail=detail or {},
        ip=ip,
        user_agent=user_agent[:255],
    )
    db.add(log)
    if commit:
        db.commit()
    return log
