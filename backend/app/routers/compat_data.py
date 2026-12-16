"""数据 / 登录态 / 系统路由（与前端契约对齐）。"""
from __future__ import annotations

import base64 as b64mod
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..data.exporter import export_records
from ..data.pipeline import purge_records
from ..db import get_db
from ..db_compat import date_expr
from ..deps import Principal, ensure_project_access, get_principal, require_role, visible_project_ids
from ..engine.http_engine import HttpClient
from ..engine.nodes import REGISTRY, execute_node, node_catalog
from ..engine.pagination import detect_pagination
from ..engine.runtime import Runtime
from ..engine.selector import detect_repeating_pattern, extract_css, extract_xpath, make_css_selector, make_xpath
from ..models import (
    AuditLog,
    ExportJob,
    LoginEvent,
    LoginProfile,
    Notification,
    Project,
    Record,
    RecordRevision,
    Run,
    Setting,
    TakeoverSession,
    Task,
    WorkerNode,
    Workflow,
)
from ..services.audit import write_audit
from ..services.feishu import send_text
from ..services.login_state import check_profile, detect_login_page, load_login_payload, store_login_payload
from ..services.ocr import available_engines, recognize
from ..services.secrets import mask
from ..services.ssrf import SSRFError, validate_url

router = APIRouter(tags=["数据与系统"])
operator = require_role("operator")
admin = require_role("admin")


def _project(db: Session, principal: Principal, project_id: str) -> Project:
    return ensure_project_access(db, principal, project_id)


# --------------------------------------------------------------------------- #
# 记录
# --------------------------------------------------------------------------- #
def _rec(rec: Record) -> dict[str, Any]:
    return {
        "id": rec.id,
        "project_id": rec.project_id,
        "task_id": rec.task_id,
        "run_id": rec.run_id,
        "source_url": rec.source_url,
        "collected_at": rec.collected_at,
        "content_hash": rec.content_hash,
        "unique_key": rec.unique_key,
        "version": rec.version,
        "change_type": rec.change_type,
        "data": rec.data or {},
    }


@router.get("/projects/{project_id}/records")
def list_records(
    project_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str = "",
    change_type: str | None = None,
    run_id: str | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    _project(db, principal, project_id)
    q = select(Record).where(
        Record.tenant_id == principal.tenant_id,
        Record.project_id == project_id,
        Record.is_current.is_(True),
        Record.is_deleted.is_(False),
    )
    if change_type:
        q = q.where(Record.change_type == change_type)
    if run_id:
        q = q.where(Record.run_id == run_id)
    if keyword:
        q = q.where(or_(Record.source_url.icontains(keyword), Record.unique_key.icontains(keyword)))
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0
    rows = db.execute(q.order_by(Record.collected_at.desc()).offset((page - 1) * page_size).limit(page_size)).scalars().all()
    return {"items": [_rec(r) for r in rows], "total": total, "page": page, "pageSize": page_size}


@router.get("/records/{record_id}")
def get_record(record_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    rec = db.get(Record, record_id)
    if rec is None or rec.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="记录不存在")
    _project(db, principal, rec.project_id)
    revisions = db.execute(
        select(RecordRevision).where(RecordRevision.record_id == rec.id).order_by(RecordRevision.version.desc())
    ).scalars().all()
    return {
        "record": _rec(rec),
        "revisions": [
            {
                "version": r.version,
                "change_type": r.change_type,
                "collected_at": r.collected_at,
                "content_hash": r.content_hash,
                "source_url": r.source_url,
                "data": r.data or {},
            }
            for r in revisions
        ],
    }


@router.delete("/records/{record_id}")
def delete_record(record_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    rec = db.get(Record, record_id)
    if rec is None or rec.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="记录不存在")
    _project(db, principal, rec.project_id)
    rec.is_deleted = True
    rec.is_current = False
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="record.delete",
        resource_type="record",
        resource_id=rec.id,
        actor=principal.user.username,
    )
    return {"ok": True}


@router.post("/projects/{project_id}/records/purge")
def purge(
    project_id: str,
    days: int = Query(90, ge=1),
    all_: bool = Query(False, alias="all"),
    principal: Principal = Depends(operator),
    db: Session = Depends(get_db),
):
    _project(db, principal, project_id)
    if all_:
        count = purge_records(db, tenant_id=principal.tenant_id, project_id=project_id,
                              older_than_days=None, archive=False)
        days = 0
    else:
        count = purge_records(db, tenant_id=principal.tenant_id, project_id=project_id, older_than_days=days)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="record.purge",
        resource_type="project",
        resource_id=project_id,
        detail={"days": days, "removed": count},
        actor=principal.user.username,
    )
    return {"ok": True, "removed": count}


# --------------------------------------------------------------------------- #
# 导出
# --------------------------------------------------------------------------- #
@router.post("/records/export")
def create_export(
    payload: dict,
    background: BackgroundTasks,
    principal: Principal = Depends(operator),
    db: Session = Depends(get_db),
):
    project = _project(db, principal, payload.get("project_id") or "")
    fmt = (payload.get("format") or "csv").lower()
    if fmt not in ("csv", "json", "jsonl", "xlsx", "sql", "sqlite"):
        raise HTTPException(status_code=400, detail="不支持的格式")
    job = ExportJob(
        tenant_id=principal.tenant_id,
        project_id=project.id,
        fmt=fmt,
        status="running",
        filters={"fields": payload.get("fields"), "run_id": payload.get("run_id")},
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    tenant_id = principal.tenant_id
    project_name = project.name
    fields = payload.get("fields")
    run_id = payload.get("run_id")

    def _run() -> None:
        from ..db import SessionLocal

        s = SessionLocal()
        try:
            result = export_records(
                s,
                tenant_id=tenant_id,
                project_id=project.id,
                fmt=fmt,
                fields=fields,
                run_id=run_id,
                filename=f"{project_name}_{job.id[:8]}.{fmt}",
            )
            row = s.get(ExportJob, job.id)
            row.file_path = result["path"]
            row.rows = result["rows"]
            row.status = "completed"
            row.finished_at = datetime.utcnow()
            s.commit()
        except Exception as exc:
            row = s.get(ExportJob, job.id)
            if row:
                row.status = "failed"
                row.error = str(exc)[:2000]
                s.commit()
        finally:
            s.close()

    background.add_task(_run)
    return {"id": job.id, "status": job.status, "format": fmt}


@router.get("/exports")
def list_exports(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    q = select(ExportJob).where(ExportJob.tenant_id == principal.tenant_id)
    scope = visible_project_ids(principal)
    if scope is not None:
        q = q.where(ExportJob.project_id.in_(scope))
    rows = db.execute(q.order_by(ExportJob.created_at.desc()).limit(50)).scalars().all()
    return [
        {
            "id": j.id,
            "project_id": j.project_id,
            "format": j.fmt,
            "status": j.status,
            "rows": j.rows,
            "error": j.error,
            "file": Path(j.file_path).name if j.file_path else "",
            "created_at": j.created_at,
            "finished_at": j.finished_at,
        }
        for j in rows
    ]


@router.get("/exports/{job_id}/download")
def download_export(job_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    job = db.get(ExportJob, job_id)
    if job is None or job.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="导出任务不存在")
    _project(db, principal, job.project_id)
    if job.status != "completed" or not job.file_path or not Path(job.file_path).exists():
        raise HTTPException(status_code=400, detail="导出文件尚未就绪")
    return FileResponse(job.file_path, filename=Path(job.file_path).name)


def _delete_export_files(jobs: list[ExportJob]) -> int:
    removed = 0
    for job in jobs:
        if job.file_path:
            path = Path(job.file_path)
            try:
                if path.exists():
                    path.unlink()
                    removed += 1
            except OSError:
                pass
    return removed


@router.delete("/exports/{job_id}")
def delete_export(job_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    job = db.get(ExportJob, job_id)
    if job is None or job.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="导出任务不存在")
    _project(db, principal, job.project_id)
    files = _delete_export_files([job])
    db.delete(job)
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="export.delete",
        resource_type="export",
        resource_id=job_id,
        detail={"files": files},
        actor=principal.user.username,
    )
    return {"ok": True, "files_removed": files}


@router.post("/exports/cleanup")
def cleanup_exports(
    payload: dict | None = None,
    principal: Principal = Depends(operator),
    db: Session = Depends(get_db),
):
    """批量清理导出任务与文件：status=completed/failed/all，days 仅清理 N 天前。"""
    payload = payload or {}
    status = (payload.get("status") or "all").lower()
    days = int(payload.get("days") or 0)
    ids = payload.get("ids") or []

    q = select(ExportJob).where(ExportJob.tenant_id == principal.tenant_id)
    if ids:
        q = q.where(ExportJob.id.in_(ids))
    elif status != "all":
        q = q.where(ExportJob.status == status)
    if days > 0:
        q = q.where(ExportJob.created_at < datetime.utcnow() - timedelta(days=days))
    scope = visible_project_ids(principal)
    if scope is not None:
        q = q.where(ExportJob.project_id.in_(scope))
    jobs = db.execute(q).scalars().all()
    if not jobs:
        return {"ok": True, "removed": 0, "files_removed": 0, "freed_bytes": 0}

    freed = 0
    for job in jobs:
        if job.file_path:
            path = Path(job.file_path)
            try:
                if path.exists():
                    freed += path.stat().st_size
            except OSError:
                pass
    files = _delete_export_files(jobs)
    for job in jobs:
        db.delete(job)
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="export.cleanup",
        resource_type="export",
        resource_id=principal.tenant_id,
        detail={"removed": len(jobs), "status": status, "days": days, "freed_bytes": freed},
        actor=principal.user.username,
    )
    return {"ok": True, "removed": len(jobs), "files_removed": files, "freed_bytes": freed}


# --------------------------------------------------------------------------- #
# 登录态
# --------------------------------------------------------------------------- #
def _profile(db: Session, principal: Principal, profile_id: str) -> LoginProfile:
    p = db.get(LoginProfile, profile_id)
    if p is None or p.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="登录态不存在")
    return p


def _pdict(p: LoginProfile) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "site": p.site,
        "mode": p.mode,
        "status": p.status,
        "check_url": p.check_url,
        "check_type": p.check_type,
        "check_expr": p.check_expr,
        "check_interval": p.check_interval,
        "last_check_at": p.last_check_at,
        "last_check_result": p.last_check_result or {},
        "visibility": p.visibility,
        "expires_at": p.expires_at,
        "created_at": p.created_at,
    }


@router.get("/sessions")
def list_profiles(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    rows = db.execute(
        select(LoginProfile).where(LoginProfile.tenant_id == principal.tenant_id).order_by(LoginProfile.created_at.desc())
    ).scalars().all()
    return [_pdict(p) for p in rows]


@router.post("/sessions")
def create_profile(payload: dict, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    if not payload.get("name"):
        raise HTTPException(status_code=400, detail="名称必填")
    profile = LoginProfile(
        tenant_id=principal.tenant_id,
        name=payload["name"],
        site=payload.get("site") or "",
        mode=payload.get("mode") or "cookie",
        status="unknown",
        check_url=payload.get("check_url") or "",
        check_type=payload.get("check_type") or "text",
        check_expr=payload.get("check_expr") or "",
        check_interval=int(payload.get("check_interval") or 1800),
        visibility=payload.get("visibility") or "private",
        owner_id=principal.user_id,
    )
    store_login_payload(profile, payload.get("payload") or {})
    db.add(profile)
    db.commit()
    db.refresh(profile)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="session.create",
        resource_type="login_profile",
        resource_id=profile.id,
        detail={"site": profile.site, "mode": profile.mode},
        actor=principal.user.username,
    )
    return _pdict(profile)


@router.patch("/sessions/{profile_id}")
def update_profile(profile_id: str, payload: dict, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    profile = _profile(db, principal, profile_id)
    if payload.get("payload") is not None:
        store_login_payload(profile, payload["payload"])
    for key in ("name", "site", "mode", "check_url", "check_type", "check_expr", "check_interval", "visibility"):
        if key in payload and payload[key] is not None:
            setattr(profile, key, payload[key])
    db.commit()
    db.refresh(profile)
    return _pdict(profile)


@router.delete("/sessions/{profile_id}")
def delete_profile(profile_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    profile = _profile(db, principal, profile_id)
    db.delete(profile)
    db.commit()
    return {"ok": True}


@router.post("/sessions/{profile_id}/check")
def check(profile_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    profile = _profile(db, principal, profile_id)
    result = check_profile(db, profile.id)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="session.check",
        resource_type="login_profile",
        resource_id=profile.id,
        detail={"status": result["status"]},
        actor=principal.user.username,
    )
    return result


@router.get("/sessions/{profile_id}/events")
def profile_events(profile_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _profile(db, principal, profile_id)
    rows = db.execute(
        select(LoginEvent).where(LoginEvent.profile_id == profile_id).order_by(LoginEvent.created_at.desc()).limit(50)
    ).scalars().all()
    return [
        {"id": e.id, "status": e.status, "detail": e.detail or {}, "screenshot": e.screenshot, "created_at": e.created_at}
        for e in rows
    ]


@router.post("/sessions/{profile_id}/capture")
def capture(profile_id: str, payload: dict, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    profile = _profile(db, principal, profile_id)
    state = payload.get("storage_state") or payload.get("state")
    cookies = payload.get("cookies")
    if state:
        store_login_payload(profile, {"mode": "storage", "storage_state": state})
        profile.mode = "storage"
    elif cookies:
        store_login_payload(profile, {"mode": "cookie", "cookies": cookies})
        profile.mode = "cookie"
    else:
        raise HTTPException(status_code=400, detail="需要 storage_state 或 cookies")
    profile.status = "valid"
    profile.last_check_at = datetime.utcnow()
    db.commit()
    return {"ok": True, "mode": profile.mode}


@router.get("/sessions/{profile_id}/payload-mask")
def payload_mask(profile_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    profile = _profile(db, principal, profile_id)
    data = load_login_payload(profile)
    masked: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, str):
            masked[key] = mask(value)
        elif isinstance(value, dict):
            masked[key] = {k: (mask(str(v)) if isinstance(v, str) else v) for k, v in value.items()}
        else:
            masked[key] = value
    return {"mode": profile.mode, "payload": masked}


@router.get("/takeovers")
def list_takeovers(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    rows = db.execute(
        select(TakeoverSession).where(TakeoverSession.tenant_id == principal.tenant_id)
        .order_by(TakeoverSession.created_at.desc()).limit(50)
    ).scalars().all()
    return [
        {
            "id": t.id,
            "run_id": t.run_id,
            "url": t.url,
            "reason": t.reason,
            "status": t.status,
            "screenshot": t.screenshot,
            "claimed_by": t.claimed_by,
            "expires_at": t.expires_at,
            "created_at": t.created_at,
        }
        for t in rows
    ]


@router.post("/takeovers/{takeover_id}/action")
def takeover_action(takeover_id: str, payload: dict, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    session = db.get(TakeoverSession, takeover_id)
    if session is None or session.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="接管会话不存在")
    action = payload.get("action") or "claim"
    if action == "claim":
        session.status = "claimed"
        session.claimed_by = principal.user_id
    elif action == "done":
        session.status = "done"
        session.result = payload.get("result") or {}
        cookies = payload.get("cookies")
        if cookies and session.profile_id:
            profile = db.get(LoginProfile, session.profile_id)
            if profile:
                store_login_payload(profile, {"mode": "cookie", "cookies": cookies})
                profile.status = "valid"
                profile.last_check_at = datetime.utcnow()
    else:
        session.status = "canceled"
    session.updated_at = datetime.utcnow()
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action=f"takeover.{action}",
        resource_type="takeover",
        resource_id=session.id,
        actor=principal.user.username,
    )
    return {"ok": True, "status": session.status}


@router.post("/login/detect")
def detect_login(payload: dict):
    return detect_login_page(payload.get("html", ""), payload.get("url", ""))


# --------------------------------------------------------------------------- #
# 系统
# --------------------------------------------------------------------------- #
def _worker_snapshot(db: Session) -> list[dict[str, Any]]:
    now = datetime.utcnow()
    cutoff = now - timedelta(minutes=10)
    rows = db.execute(
        select(WorkerNode)
        .where(WorkerNode.last_heartbeat >= cutoff)
        .order_by(WorkerNode.last_heartbeat.desc())
        .limit(20)
    ).scalars().all()
    return [
        {
            "id": w.id,
            "name": w.name,
            "hostname": w.hostname,
            "status": "online" if w.last_heartbeat and (now - w.last_heartbeat).total_seconds() < 60 else "offline",
            "concurrency": w.concurrency,
            "running": w.running,
            "capabilities": w.capabilities or [],
            "load": w.load or {},
            "last_heartbeat": w.last_heartbeat,
        }
        for w in rows
    ]


@router.get("/system/health")
def health():
    try:
        import playwright  # noqa: F401

        pw = True
    except Exception:
        pw = False
    return {
        "status": "ok",
        "time": datetime.utcnow().isoformat(),
        "app": settings.app_name,
        "env": settings.env,
        "database": settings.db_kind,
        "playwright": {"installed": pw, "enabled": settings.playwright_enabled},
        "ocr": available_engines(),
    }


@router.get("/system/nodes")
def nodes(principal: Principal = Depends(get_principal)):
    return node_catalog()


@router.get("/system/stats")
def system_stats(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    tid = principal.tenant_id
    # 非管理员只统计自己名下的项目，管理员看全租户
    scope = visible_project_ids(principal)

    def _scoped(stmt, column):
        return stmt if scope is None else stmt.where(column.in_(scope))

    project_q = select(func.count(Project.id)).where(Project.tenant_id == tid, Project.deleted_at.is_(None))
    if scope is not None:
        project_q = project_q.where(Project.created_by == principal.user_id)
    project_count = db.execute(project_q).scalar() or 0

    record_count = db.execute(_scoped(select(func.count(Record.id)).where(Record.tenant_id == tid), Record.project_id)).scalar() or 0
    run_counts = dict(
        db.execute(_scoped(select(Run.status, func.count(Run.id)).where(Run.tenant_id == tid), Run.project_id).group_by(Run.status)).all()
    )
    task_counts = dict(
        db.execute(_scoped(select(Task.status, func.count(Task.id)).where(Task.tenant_id == tid), Task.project_id).group_by(Task.status)).all()
    )
    since = datetime.utcnow() - timedelta(days=7)
    day = date_expr(Record.collected_at)
    trend_q = (
        select(day, func.count(Record.id))
        .where(Record.tenant_id == tid, Record.collected_at >= since)
        .group_by(day)
        .order_by(day)
    )
    trend = db.execute(_scoped(trend_q, Record.project_id)).all()
    recent_q = select(Run).where(Run.tenant_id == tid)
    if scope is not None:
        recent_q = recent_q.where(Run.project_id.in_(scope))
    recent = db.execute(recent_q.order_by(Run.created_at.desc()).limit(8)).scalars().all()
    done = run_counts.get("completed", 0) + run_counts.get("partial", 0)
    total = done + run_counts.get("failed", 0)
    return {
        "projects": project_count,
        "records": record_count,
        "runs": run_counts,
        "tasks": task_counts,
        "successRate": round(done / total * 100, 1) if total else 0.0,
        "trend": [{"date": str(d), "count": c} for d, c in trend],
        "recentRuns": [
            {"id": r.id, "project_id": r.project_id, "status": r.status, "created_at": r.created_at, "stats": r.stats or {}}
            for r in recent
        ],
        "workers": _worker_snapshot(db),
        "queue": task_counts,
    }


@router.get("/system/workers")
def workers(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return _worker_snapshot(db)


@router.get("/system/audit")
def audit_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    action: str | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    q = select(AuditLog).where(AuditLog.tenant_id == principal.tenant_id)
    if action:
        q = q.where(AuditLog.action.ilike(f"{action}%"))
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0
    rows = db.execute(q.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size)).scalars().all()
    return {
        "items": [
            {
                "id": a.id,
                "user_id": a.user_id,
                "actor": a.actor,
                "action": a.action,
                "resource_type": a.resource_type,
                "resource_id": a.resource_id,
                "detail": a.detail or {},
                "ip": a.ip,
                "created_at": a.created_at,
            }
            for a in rows
        ],
        "total": total,
        "page": page,
        "pageSize": page_size,
    }


@router.get("/system/settings")
def get_settings(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    rows = db.execute(select(Setting).where(Setting.tenant_id == principal.tenant_id)).scalars().all()
    data = {r.key: r.value for r in rows}
    data.setdefault("ocr.engine", {"engine": settings.default_ocr_engine})
    smtp = dict(data.get("notify.smtp") or {})
    if smtp:
        smtp["password_set"] = bool(smtp.get("password"))
        smtp["password"] = ""
        data["notify.smtp"] = smtp
    return data


@router.put("/system/settings")
def put_settings(payload: dict, principal: Principal = Depends(admin), db: Session = Depends(get_db)):
    key = payload.get("key")
    if not key:
        raise HTTPException(status_code=400, detail="key 必填")
    value = payload.get("value")
    if not isinstance(value, dict):
        value = {"value": value}
    row = db.execute(select(Setting).where(Setting.tenant_id == principal.tenant_id, Setting.key == key)).scalars().first()

    if key == "notify.smtp":
        from ..services.mailer import normalize_recipients

        value = dict(value)
        value["to"] = normalize_recipients(value.get("to"))
        value.pop("password_set", None)
        incoming = str(value.get("password") or "")
        if incoming:
            value["password"] = incoming
        elif row is not None and isinstance(row.value, dict) and row.value.get("password"):
            # 前端回传空密码表示保留原密码
            value["password"] = row.value["password"]
        else:
            value["password"] = ""
        for field in ("host", "username", "from_addr", "from_name"):
            if field in value:
                value[field] = str(value.get(field) or "").strip()
        try:
            value["port"] = int(value.get("port") or 0) or (465 if value.get("security") == "ssl" else 587)
        except (TypeError, ValueError):
            value["port"] = 587

    if row is None:
        row = Setting(tenant_id=principal.tenant_id, key=key, value=value)
        db.add(row)
    else:
        row.value = value
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="setting.update",
        resource_type="setting",
        resource_id=key,
        detail={"value": {k: ("***" if k == "password" else v) for k, v in value.items()}} if isinstance(value, dict) else {"value": value},
        actor=principal.user.username,
    )
    result = dict(value)
    if key == "notify.smtp":
        result["password_set"] = bool(result.get("password"))
        result["password"] = ""
    return {"ok": True, "key": key, "value": result}


@router.post("/system/notify/test")
def notify_test(payload: dict, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    from ..services.notifier import notify_event

    webhook = payload.get("webhook") or ""
    secret = payload.get("secret") or ""
    text = payload.get("text") or "珠珠侠 测试消息"
    channel = str(payload.get("channel") or "auto").lower()

    if channel == "email" or payload.get("smtp") or (payload.get("to") and not webhook):
        from ..services.mailer import build_mail, normalize_recipients, recipients_of, resolve_smtp, send_mail

        cfg = resolve_smtp(db, principal.tenant_id)
        for field in ("host", "port", "username", "password", "from_addr", "from_name", "security"):
            if payload.get(field) not in (None, ""):
                cfg[field] = payload[field]
        recipients = normalize_recipients(payload.get("to")) or recipients_of(cfg)
        if not recipients:
            raise HTTPException(status_code=400, detail="请先配置收件人邮箱")
        subject, text_body, html = build_mail(
            event="test",
            status="",
            project_name="平台设置",
            run_id="",
            stats=None,
        )
        if text:
            text_body = text
            html = f"<div style='font-family:sans-serif'>{text}</div>"
        ok, info = send_mail(cfg, subject, html=html, text=text_body, to=recipients)
        db.add(
            Notification(
                tenant_id=principal.tenant_id,
                channel="email",
                event="test",
                target=",".join(recipients)[:200],
                status="sent" if ok else "failed",
                payload={"subject": subject, "text": text_body},
                response=info[:2000] if ok else "",
                error="" if ok else info[:2000],
            )
        )
        db.commit()
        if not ok:
            raise HTTPException(status_code=502, detail=f"发送失败: {info}")
        return {"sent": True, "channel": "email", "info": info}

    if webhook:
        from ..services.notifier import _send_with_retry

        payload_body = {"msg_type": "text", "content": {"text": text}}
        ok, resp, err = _send_with_retry(webhook, payload_body, secret)
        db.add(
            Notification(
                tenant_id=principal.tenant_id,
                channel="feishu",
                event="test",
                target=webhook[:200],
                status="sent" if ok else "failed",
                payload=payload_body,
                response=json.dumps(resp, ensure_ascii=False)[:2000] if resp else "",
                error=err[:2000],
            )
        )
        db.commit()
        if not ok:
            raise HTTPException(status_code=502, detail=f"发送失败: {err or '未知错误'}")
        return {"sent": True, "channel": "feishu", "response": resp}

    result = notify_event(
        db,
        tenant_id=principal.tenant_id,
        project=None,
        event="test",
        text=text,
        force=True,
    )
    if not result.get("sent"):
        raise HTTPException(status_code=502, detail=result.get("error") or result.get("reason") or "发送失败")
    return result


@router.get("/system/ocr/engines")
def ocr_engines():
    return {"available": available_engines(), "default": settings.default_ocr_engine}


@router.post("/system/ocr/recognize")
def ocr_recognize(payload: dict):
    raw = b""
    if payload.get("image_url"):
        try:
            validate_url(payload["image_url"], allow_private=False, allow_hosts=settings.ssrf_allow_hosts)
        except SSRFError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        client = HttpClient()
        try:
            raw = client.get(payload["image_url"]).content
        finally:
            client.close()
    elif payload.get("base64"):
        raw = b64mod.b64decode(str(payload["base64"]).split(",", 1)[-1])
    if not raw:
        raise HTTPException(status_code=400, detail="需要 image_url 或 base64")
    return recognize(raw, engine=payload.get("engine") or "auto").to_dict()


@router.post("/system/ocr/upload")
async def ocr_upload(file: UploadFile = File(...), engine: str = "auto"):
    return recognize(await file.read(), engine=engine).to_dict()


# --------------------------------------------------------------------------- #
# 选择器探针
# --------------------------------------------------------------------------- #
def _fetch_html(url: str) -> str:
    try:
        validate_url(url, allow_private=False, allow_hosts=settings.ssrf_allow_hosts)
    except SSRFError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    client = HttpClient()
    try:
        res = client.get(url, timeout=25)
    finally:
        client.close()
    if res.error:
        raise HTTPException(status_code=502, detail=res.error)
    return res.text


def _detect_page(html: str) -> dict[str, Any]:
    import re

    low = html.lower()
    scripts = len(re.findall(r"<script", low))
    return {
        "isSpa": 'id="app"' in low or "__next_data__" in low or "window.__nuxt__" in low,
        "scriptCount": scripts,
        "requiresBrowser": scripts > 8 and len(re.sub(r"<[^>]+>", "", html).strip()) < 2000,
        "hasForms": "<form" in low,
        "hasJsonLd": "application/ld+json" in low,
    }


@router.post("/system/selector/probe")
def selector_probe(payload: dict, principal: Principal = Depends(get_principal)):
    html = payload.get("html") or ""
    url = payload.get("url") or ""
    if not html:
        html = _fetch_html(url)
    selector = (payload.get("selector") or "").strip()
    attr = payload.get("attr") or "text"
    kind = payload.get("kind") or "css"
    matches: list[str] = []
    if selector:
        if kind == "xpath" or selector.startswith("/"):
            matches = extract_xpath(html, selector, attr=attr, all_matches=True)
        else:
            try:
                matches = extract_css(html, selector, attr=attr, all_matches=True)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"选择器错误: {exc}") from exc
    rules = detect_pagination(html, url)
    return {
        "url": url,
        "html_length": len(html),
        "selector": selector,
        "matchCount": len(matches),
        "matches": matches[:50],
        "pagination": [r.to_dict() for r in rules[:5]],
        "detectedPage": _detect_page(html),
        "suggestions": [{"selector": selector, "count": len(matches), "unique": len(matches) == 1}] if selector else [],
    }


@router.post("/system/selector/list")
def selector_list(payload: dict):
    html = payload.get("html") or _fetch_html(payload.get("url") or "")
    return detect_repeating_pattern(html, payload.get("selector") or "")


@router.post("/system/selector/pagination")
def selector_pagination(payload: dict):
    html = payload.get("html") or _fetch_html(payload.get("url") or "")
    return {"rules": [r.to_dict() for r in detect_pagination(html, payload.get("url") or "")]}


@router.post("/system/selector/auto")
def selector_auto(payload: dict):
    html = payload.get("html") or ""
    return {
        "css": make_css_selector(
            html,
            tag=payload.get("tag") or "div",
            text=payload.get("text") or "",
            classes=payload.get("classes") or [],
            attrs=payload.get("attrs") or {},
        ),
        "xpath": make_xpath(html, tag=payload.get("tag") or "div", text=payload.get("text") or ""),
    }


@router.get("/system/security/check-url")
def check_url(url: str, principal: Principal = Depends(get_principal)):
    try:
        return {"allowed": True, **validate_url(url, allow_private=False, allow_hosts=settings.ssrf_allow_hosts)}
    except SSRFError as exc:
        return {"allowed": False, "error": str(exc)}


@router.post("/system/debug/node")
def debug_node(payload: dict, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    from ..engine.context import RunContext
    from ..engine.workflow import GraphError, run_graph, upstream_graph

    node = payload.get("node") or {}
    if node.get("type") not in REGISTRY:
        raise HTTPException(status_code=400, detail="未知节点类型")
    project = None
    if payload.get("project_id"):
        project = _project(db, principal, payload["project_id"])
    if project is None:
        project = Project(tenant_id=principal.tenant_id, name="debug", config={})

    graph = payload.get("graph")
    if graph is None and project.workflow_id:
        workflow = db.get(Workflow, project.workflow_id)
        graph = workflow.graph if workflow else None
    if graph is not None:
        try:
            graph = upstream_graph(graph, node)
        except GraphError as exc:
            return {"ok": False, "error": str(exc), "logs": []}
    else:
        graph = {"nodes": [node], "edges": []}

    run = Run(
        tenant_id=principal.tenant_id,
        project_id=project.id,
        status="running",
        trigger="debug",
        params=payload.get("vars") or {},
        graph_snapshot=graph,
        created_by=principal.user_id,
        started_at=datetime.utcnow(),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    ctx = RunContext(db, run, project, None, params=payload.get("vars") or {})
    rt = Runtime(ctx)
    rt.vars.update(payload.get("vars") or {})
    rt.accept_input(payload.get("input", {}))
    ok = False
    try:
        if payload.get("preview_input"):
            summary = run_graph(rt, graph, max_steps=500, stop_before=node["id"])
            if summary.get("stoppedBefore") != node["id"]:
                raise ValueError("上游条件分支未到达当前节点，请检查分支条件")
            source = rt.input
            source_error = ""
            list_candidates = []
            if node["type"] == "extract.json":
                from ..engine.data_shape import discover_json_lists, read_json_source

                try:
                    source = read_json_source(rt, node.get("config") or {})
                    list_candidates = discover_json_lists(source)
                except ValueError as exc:
                    source_error = str(exc)
            elif node["type"] == "data.store":
                from ..engine.data_shape import storage_records

                source = storage_records(rt, {k: v for k, v in (node.get("config") or {}).items() if k == "source"})
            ok = True
            return {"ok": True, "source": source, "input": rt.input, "source_error": source_error, "list_candidates": list_candidates,
                    "upstream_nodes": list(rt.node_outputs), "logs": ctx.logs[-40:]}
        if len(graph["nodes"]) > 1:
            run_graph(rt, graph, max_steps=500, stop_at=node["id"])
            result = rt.node_outputs.get(node["id"])
            if result is None:
                raise ValueError("上游条件分支未到达当前节点，请检查分支条件")
        else:
            result = execute_node(node, rt)
        ok = result.get("status") not in ("error", "timeout")
        if not ok:
            run.error = str(result.get("message") or "节点执行失败")
        return {
            "ok": ok,
            "error": run.error if not ok else "",
            "result": result,
            "input": rt.input,
            "upstream_nodes": [key for key in rt.node_outputs if key != node["id"]],
            "items": ctx.items[:20],
            "vars": {k: v for k, v in rt.vars.items() if k != "html"},
            "html_preview": (rt.html or "")[:2000],
            "stats": ctx.snapshot_stats(),
            "logs": ctx.logs[-40:],
        }
    except Exception as exc:
        run.error = f"{type(exc).__name__}: {exc}"
        return {"ok": False, "error": run.error, "logs": ctx.logs[-20:]}
    finally:
        rt.close()
        run.status = "completed" if ok else "failed"
        run.stats = ctx.snapshot_stats()
        run.finished_at = datetime.utcnow()
        db.commit()


# --------------------------------------------------------------------------- #
# 前端登录配套
# --------------------------------------------------------------------------- #
@router.get("/auth/user-info")
def user_info(principal: Principal = Depends(get_principal)):
    user = principal.user
    return {
        "userId": user.id,
        "username": user.username,
        "realName": user.display_name or user.username,
        "avatar": "",
        "homePath": "/dashboard/overview",
        "roles": [user.role],
        "tenantId": principal.tenant_id,
        "tenantName": principal.tenant.name,
        "email": user.email,
    }


@router.get("/auth/codes")
def auth_codes(principal: Principal = Depends(get_principal)):
    if principal.role in ("owner", "admin"):
        return ["*:*:*"]
    if principal.role == "operator":
        return ["spider:project:write", "spider:run:write", "spider:data:read"]
    return ["spider:data:read"]


@router.get("/tenants/quota")
def tenant_quota(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    from ..models import User
    from ..services.quotas import effective_quota

    users = db.execute(select(func.count(User.id)).where(User.tenant_id == principal.tenant_id)).scalar() or 0
    projects = db.execute(
        select(func.count(Project.id)).where(Project.tenant_id == principal.tenant_id, Project.deleted_at.is_(None))
    ).scalar() or 0
    records = db.execute(select(func.count(Record.id)).where(Record.tenant_id == principal.tenant_id)).scalar() or 0
    return {
        "limits": effective_quota(principal.tenant.quota),
        "unlimited": ["tenants", "projects", "tasks", "runs"],
        "usage": {"users": users, "projects": projects, "records": records},
    }


# --------------------------------------------------------------------------- #
# 通知中心
# --------------------------------------------------------------------------- #
@router.get("/notifications")
def list_notifications(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    status: str | None = None,
    event: str | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    from ..services.notifier import list_notifications as _list

    return _list(db, principal.tenant_id, page=page, page_size=page_size, status=status, event=event)


@router.post("/notifications/{notification_id}/retry")
def retry_notification(
    notification_id: str,
    principal: Principal = Depends(operator),
    db: Session = Depends(get_db),
):
    from ..services.notifier import retry_notification as _retry

    result = _retry(db, principal.tenant_id, notification_id)
    if not result.get("ok") and result.get("reason"):
        raise HTTPException(status_code=400, detail=result["reason"])
    return result


@router.get("/notifications/events")
def notification_events(principal: Principal = Depends(get_principal)):
    return {
        "events": [
            {"value": "run.completed", "label": "采集完成"},
            {"value": "run.partial", "label": "部分失败"},
            {"value": "run.failed", "label": "采集失败"},
            {"value": "login.invalid", "label": "登录态失效"},
            {"value": "takeover.required", "label": "需要人工接管"},
        ],
        "defaults": ["run.completed", "run.partial", "run.failed", "login.invalid", "takeover.required"],
    }


# --------------------------------------------------------------------------- #
# 账号级偏好（跨浏览器/设备持久化）
# --------------------------------------------------------------------------- #
PREF_KEY_PREFIX = "user.preferences."

PREF_SECTIONS = {
    "ui": {
        "theme": {"mode", "colorPrimary", "radius", "fontSize"},
        "app": {
            "layout",
            "locale",
            "defaultHomePath",
            "watermark",
            "watermarkContent",
            "compact",
            "contentCompact",
            "colorWeakMode",
            "colorGrayMode",
            "timezone",
        },
        "sidebar": {"collapsed", "width", "collapsedButton"},
        "tabbar": {"enable", "keepAlive", "showIcon", "persist"},
        "breadcrumb": {"enable", "showIcon"},
        "footer": {"enable", "fixed"},
        "navigation": {"styleType", "accordion", "split"},
        "widget": {
            "globalSearch",
            "themeToggle",
            "languageToggle",
            "fullscreen",
            "notification",
            "refresh",
            "lockScreen",
            "sidebarToggle",
        },
    },
    "data": {"pageSize", "defaultProjectId"},
    "notify": {"email", "feishuOpenId", "receiveRunResult"},
}


def _pref_key(user_id: str) -> str:
    return f"{PREF_KEY_PREFIX}{user_id}"


def _sanitize_preferences(payload: dict) -> dict:
    out: dict[str, Any] = {}
    for section, allowed in PREF_SECTIONS.items():
        incoming = payload.get(section)
        if not isinstance(incoming, dict):
            continue
        if section == "ui":
            clean: dict[str, Any] = {}
            for group, fields in allowed.items():
                incoming_group = incoming.get(group)
                if isinstance(incoming_group, dict):
                    clean[group] = {k: v for k, v in incoming_group.items() if k in fields}
            out["ui"] = clean
        else:
            out[section] = {k: v for k, v in incoming.items() if k in allowed}
    return out


def _merge_preferences(base: dict, patch: dict) -> dict:
    merged = {k: dict(v) if isinstance(v, dict) else v for k, v in (base or {}).items()}
    for section, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(section), dict):
            target = merged[section]
            for key, sub in value.items():
                if isinstance(sub, dict) and isinstance(target.get(key), dict):
                    target[key] = {**target[key], **sub}
                else:
                    target[key] = sub
        else:
            merged[section] = value
    return merged


@router.get("/users/me/preferences")
def get_my_preferences(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    row = db.execute(
        select(Setting).where(Setting.tenant_id == principal.tenant_id, Setting.key == _pref_key(principal.user_id))
    ).scalars().first()
    value = row.value if row and isinstance(row.value, dict) else {}
    return {
        "preferences": value.get("preferences", {}),
        "updated_at": value.get("updated_at"),
        "defaults": {
            "data": {"pageSize": 20, "defaultProjectId": ""},
            "notify": {"email": principal.user.email or "", "feishuOpenId": "", "receiveRunResult": True},
        },
    }


@router.put("/users/me/preferences")
def save_my_preferences(payload: dict, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    key = _pref_key(principal.user_id)
    row = db.execute(
        select(Setting).where(Setting.tenant_id == principal.tenant_id, Setting.key == key)
    ).scalars().first()
    current = row.value if row and isinstance(row.value, dict) else {}
    current_prefs = current.get("preferences", {})
    incoming = _sanitize_preferences(payload.get("preferences") or payload or {})
    merged = _merge_preferences(current_prefs, incoming)
    value = {"preferences": merged, "updated_at": datetime.utcnow().isoformat(timespec="seconds")}
    if row is None:
        row = Setting(tenant_id=principal.tenant_id, key=key, value=value)
        db.add(row)
    else:
        row.value = value
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="preference.save",
        resource_type="user",
        resource_id=principal.user_id,
        detail={"sections": list(merged.keys())},
        actor=principal.user.username,
    )
    return value


@router.delete("/users/me/preferences")
def reset_my_preferences(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    row = db.execute(
        select(Setting).where(Setting.tenant_id == principal.tenant_id, Setting.key == _pref_key(principal.user_id))
    ).scalars().first()
    if row is not None:
        db.delete(row)
        db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- #
# 账号资料（持久化到用户表）
# --------------------------------------------------------------------------- #
@router.get("/users/me/profile")
def get_my_profile(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    user = principal.user
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "email": user.email,
        "role": user.role,
        "tenant_id": principal.tenant_id,
        "tenant_name": principal.tenant.name,
        "last_login_at": user.last_login_at,
        "created_at": user.created_at,
        "quota": user.quota or {},
    }


@router.patch("/users/me/profile")
def update_my_profile(
    payload: dict,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    user = principal.user
    changed: list[str] = []
    if "display_name" in payload:
        name = str(payload["display_name"] or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="显示名不能为空")
        user.display_name = name[:120]
        changed.append("display_name")
    if "email" in payload:
        email = str(payload["email"] or "").strip()
        if email and "@" not in email:
            raise HTTPException(status_code=400, detail="邮箱格式不正确")
        user.email = email[:190]
        changed.append("email")
    if "password" in payload and payload["password"]:
        pwd = str(payload["password"])
        if len(pwd) < 6:
            raise HTTPException(status_code=400, detail="密码至少 6 位")
        from ..security import hash_password

        user.password_hash = hash_password(pwd)
        changed.append("password")
    if not changed:
        return {"ok": True, "changed": []}
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="user.profile.update",
        resource_type="user",
        resource_id=user.id,
        detail={"fields": changed},
        actor=user.username,
    )
    return {"ok": True, "changed": changed}



