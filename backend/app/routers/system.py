"""系统路由：健康检查、运行信息、认证依赖、审计、Worker、队列、域名策略、系统设置。"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import Principal, get_principal, require_role
from ..models import (
    AuditLog,
    DomainPolicy,
    Project,
    Record,
    Run,
    Setting,
    Task,
    WorkerNode,
    utcnow,
)
from ..services.audit import write_audit
from ..services.ocr import available_engines
from ..tasks.queue import positions, queue_stats


# --------------------------------------------------------------------------- #
# 认证依赖（其余路由统一复用）
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# 认证依赖（复用 app.deps.Principal，其余路由统一导入这两个别名）
# --------------------------------------------------------------------------- #
CurrentUserDep = Annotated[Principal, Depends(get_principal)]
AdminUser = Annotated[Principal, Depends(require_role("admin"))]

ONLINE_WINDOW = 60  # 秒


def client_meta(request: Request) -> dict[str, str]:
    ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else ""
    )
    return {"ip": ip, "user_agent": request.headers.get("user-agent", "")}


# --------------------------------------------------------------------------- #
# 路由
# --------------------------------------------------------------------------- #
router = APIRouter(prefix="/system", tags=["system"])


@router.get("/info", summary="运行信息与能力探测")
def info(user: CurrentUserDep) -> dict[str, Any]:
    return {
        "app": settings.app_name,
        "version": "1.0.0",
        "env": settings.env,
        "apiPrefix": settings.api_prefix,
        "demoMode": settings.demo_mode,
        "database": settings.db_kind,
        "features": {
            "playwright": settings.playwright_enabled,
            "ocr": available_engines(),
            "scheduler": True,
            "websocket": True,
        },
        "defaults": {
            "rpm": settings.max_requests_per_minute_default,
            "concurrency": settings.max_concurrency_default,
            "maxPages": settings.max_pages_default,
            "leaseSeconds": settings.lease_seconds,
            "maxAttempts": settings.max_attempts_default,
        },
        "user": {"id": user.user_id, "role": user.role, "tenant": user.tenant_id},
    }


@router.get("/stats", summary="平台概览统计")
def stats(user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    tenant = user.tenant_id

    def _count(stmt) -> int:
        return int(db.execute(stmt).scalar() or 0)

    projects_total = _count(
        select(func.count(Project.id)).where(
            Project.tenant_id == tenant, Project.deleted_at.is_(None)
        )
    )
    records_total = _count(
        select(func.count(Record.id)).where(
            Record.tenant_id == tenant, Record.is_current.is_(True), Record.is_deleted.is_(False)
        )
    )
    runs_total = _count(select(func.count(Run.id)).where(Run.tenant_id == tenant))
    active_runs = _count(
        select(func.count(Run.id)).where(
            Run.tenant_id == tenant, Run.status.in_(["queued", "running"])
        )
    )
    last_run = db.execute(
        select(Run).where(Run.tenant_id == tenant).order_by(Run.created_at.desc()).limit(1)
    ).scalars().first()
    since = utcnow() - timedelta(days=7)
    last7 = _count(
        select(func.count(Record.id)).where(
            Record.tenant_id == tenant, Record.collected_at >= since
        )
    )
    return {
        "projects": projects_total,
        "records": records_total,
        "runs": runs_total,
        "activeRuns": active_runs,
        "recordsLast7d": last7,
        "queue": queue_stats(db, tenant),
        "lastRun": {
            "id": last_run.id,
            "status": last_run.status,
            "createdAt": last_run.created_at,
            "projectId": last_run.project_id,
        }
        if last_run
        else None,
    }


# --------------------------------------------------------------------------- #
# 队列 / Worker
# --------------------------------------------------------------------------- #
@router.get("/queue", summary="队列状态")
def queue_status(user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    return {
        "tenant": queue_stats(db, user.tenant_id),
        "global": queue_stats(db),
        "positions": positions(db, user.tenant_id),
    }


@router.get("/workers", summary="Worker 节点列表")
def list_workers(user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.execute(select(WorkerNode).order_by(WorkerNode.last_heartbeat.desc())).scalars().all()
    threshold = utcnow() - timedelta(seconds=ONLINE_WINDOW)
    return {
        "items": [
            {
                "id": w.id,
                "name": w.name,
                "hostname": w.hostname,
                "pid": w.pid,
                "status": "online" if w.last_heartbeat >= threshold else "offline",
                "capabilities": w.capabilities or [],
                "concurrency": w.concurrency,
                "running": w.running,
                "load": w.load or {},
                "version": w.version,
                "startedAt": w.started_at,
                "lastHeartbeat": w.last_heartbeat,
            }
            for w in rows
        ],
        "onlineWindow": ONLINE_WINDOW,
    }


@router.post("/workers/prune", summary="清理离线 Worker 记录")
def prune_workers(
    user: AdminUser,
    request: Request,
    older_than_seconds: int = Query(default=300, ge=30, le=86400),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    threshold = utcnow() - timedelta(seconds=older_than_seconds)
    rows = db.execute(select(WorkerNode).where(WorkerNode.last_heartbeat < threshold)).scalars().all()
    for w in rows:
        db.delete(w)
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="system.workers.prune",
        resource_type="worker",
        detail={"removed": len(rows)},
        **client_meta(request),
    )
    return {"removed": len(rows)}


# --------------------------------------------------------------------------- #
# 审计
# --------------------------------------------------------------------------- #
@router.get("/audit", summary="审计日志查询")
def list_audit(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    action: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    cond = [AuditLog.tenant_id == user.tenant_id]
    if action:
        cond.append(AuditLog.action.ilike(f"{action}%"))
    if user_id:
        cond.append(AuditLog.user_id == user_id)
    if resource_type:
        cond.append(AuditLog.resource_type == resource_type)
    if start:
        cond.append(AuditLog.created_at >= start)
    if end:
        cond.append(AuditLog.created_at <= end)

    total = int(db.execute(select(func.count(AuditLog.id)).where(*cond)).scalar() or 0)
    rows = db.execute(
        select(AuditLog)
        .where(*cond)
        .order_by(AuditLog.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).scalars().all()
    return {
        "total": total,
        "page": page,
        "size": size,
        "items": [
            {
                "id": a.id,
                "action": a.action,
                "actor": a.actor,
                "userId": a.user_id,
                "resourceType": a.resource_type,
                "resourceId": a.resource_id,
                "detail": a.detail or {},
                "ip": a.ip,
                "userAgent": a.user_agent,
                "createdAt": a.created_at,
            }
            for a in rows
        ],
    }


# --------------------------------------------------------------------------- #
# 系统设置
# --------------------------------------------------------------------------- #
class SettingIn(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    value: dict[str, Any] = Field(default_factory=dict)


class SettingsBulkIn(BaseModel):
    items: list[SettingIn] = Field(default_factory=list)


@router.get("/settings", summary="读取系统设置")
def get_settings_all(user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.execute(select(Setting).where(Setting.tenant_id == user.tenant_id)).scalars().all()
    values = {s.key: s.value for s in rows}
    defaults = {
        "notify": {"channel": "feishu", "enabled": False, "on": ["run.finished"]},
        "limits": {
            "rpm": settings.max_requests_per_minute_default,
            "concurrency": settings.max_concurrency_default,
            "maxPages": settings.max_pages_default,
            "delayMs": 300,
        },
        "retention": {"recordsDays": 90, "eventsDays": 30, "keepHistory": True},
        "security": {"allowSignup": settings.allow_signup, "requireMfa": False},
    }
    defaults.update(values)
    return {"values": defaults, "updatedKeys": list(values.keys())}


@router.put("/settings", summary="批量写入系统设置")
def put_settings(
    body: SettingsBulkIn,
    user: AdminUser,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    saved = []
    for item in body.items:
        row = db.execute(
            select(Setting).where(Setting.tenant_id == user.tenant_id, Setting.key == item.key)
        ).scalars().first()
        if row is None:
            row = Setting(tenant_id=user.tenant_id, key=item.key, value=item.value)
            db.add(row)
        else:
            row.value = item.value
            row.updated_at = utcnow()
        saved.append(item.key)
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="system.settings.update",
        resource_type="setting",
        detail={"keys": saved},
        **client_meta(request),
    )
    return {"saved": saved}


# --------------------------------------------------------------------------- #
# 域名策略
# --------------------------------------------------------------------------- #
class DomainPolicyIn(BaseModel):
    domain: str = Field(min_length=1, max_length=190)
    requests_per_minute: int = Field(default=60, ge=1, le=6000)
    concurrency: int = Field(default=2, ge=1, le=64)
    max_pages: int = Field(default=50, ge=1, le=100000)
    delay_ms: int = Field(default=300, ge=0, le=60000)
    allow_private_ip: bool = False
    respect_robots: bool = True
    allowed: bool = True


class DomainPolicyPatch(BaseModel):
    requests_per_minute: int | None = Field(default=None, ge=1, le=6000)
    concurrency: int | None = Field(default=None, ge=1, le=64)
    max_pages: int | None = Field(default=None, ge=1, le=100000)
    delay_ms: int | None = Field(default=None, ge=0, le=60000)
    allow_private_ip: bool | None = None
    respect_robots: bool | None = None
    allowed: bool | None = None


def _policy_out(p: DomainPolicy) -> dict[str, Any]:
    return {
        "id": p.id,
        "domain": p.domain,
        "requestsPerMinute": p.requests_per_minute,
        "concurrency": p.concurrency,
        "maxPages": p.max_pages,
        "delayMs": p.delay_ms,
        "allowPrivateIp": p.allow_private_ip,
        "respectRobots": p.respect_robots,
        "allowed": p.allowed,
        "updatedAt": p.updated_at,
    }


@router.get("/domain-policies", summary="域名策略列表")
def list_domain_policies(user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.execute(
        select(DomainPolicy)
        .where(DomainPolicy.tenant_id == user.tenant_id)
        .order_by(DomainPolicy.domain.asc())
    ).scalars().all()
    return {"items": [_policy_out(p) for p in rows]}


@router.post("/domain-policies", status_code=status.HTTP_201_CREATED, summary="新增域名策略")
def create_domain_policy(
    body: DomainPolicyIn,
    user: AdminUser,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    domain = body.domain.strip().lower()
    exists = db.execute(
        select(DomainPolicy).where(
            DomainPolicy.tenant_id == user.tenant_id, DomainPolicy.domain == domain
        )
    ).scalars().first()
    if exists is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "该域名策略已存在")
    policy = DomainPolicy(
        tenant_id=user.tenant_id,
        domain=domain,
        requests_per_minute=body.requests_per_minute,
        concurrency=body.concurrency,
        max_pages=body.max_pages,
        delay_ms=body.delay_ms,
        allow_private_ip=body.allow_private_ip,
        respect_robots=body.respect_robots,
        allowed=body.allowed,
    )
    db.add(policy)
    db.commit()
    db.refresh(policy)
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="system.domain_policy.create",
        resource_type="domain_policy",
        resource_id=policy.id,
        detail={"domain": domain},
        **client_meta(request),
    )
    return _policy_out(policy)


@router.patch("/domain-policies/{policy_id}", summary="更新域名策略")
def patch_domain_policy(
    policy_id: str,
    body: DomainPolicyPatch,
    user: AdminUser,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    policy = db.get(DomainPolicy, policy_id)
    if policy is None or policy.tenant_id != user.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "域名策略不存在")
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(policy, field, value)
    policy.updated_at = utcnow()
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="system.domain_policy.update",
        resource_type="domain_policy",
        resource_id=policy.id,
        detail=body.model_dump(exclude_none=True),
        **client_meta(request),
    )
    return _policy_out(policy)


@router.delete("/domain-policies/{policy_id}", summary="删除域名策略")
def delete_domain_policy(
    policy_id: str,
    user: AdminUser,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    policy = db.get(DomainPolicy, policy_id)
    if policy is None or policy.tenant_id != user.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "域名策略不存在")
    db.delete(policy)
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="system.domain_policy.delete",
        resource_type="domain_policy",
        resource_id=policy_id,
        **client_meta(request),
    )
    return {"deleted": policy_id}


@router.get("/ocr/engines", summary="OCR 引擎可用性")
def ocr_engines(user: CurrentUserDep) -> dict[str, Any]:
    engines = available_engines()
    return {"available": engines, "default": settings.default_ocr_engine, "any": any(engines.values())}
