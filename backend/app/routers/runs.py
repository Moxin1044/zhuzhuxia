"""运行路由：创建运行、查询、取消、重试、续跑、事件流数据、断点、结果。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    Project,
    Record,
    Run,
    RunEvent,
    Task,
    Workflow,
    utcnow,
)
from ..services.audit import write_audit
from ..tasks.queue import cancel as cancel_tasks
from ..tasks.queue import enqueue
from .system import CurrentUserDep, client_meta


router = APIRouter(prefix="/runs", tags=["runs"])

ACTIVE = ("queued", "running")
TERMINAL = ("completed", "partial", "failed", "canceled")


# --------------------------------------------------------------------------- #
# 载荷
# --------------------------------------------------------------------------- #
class RunIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=32)
    params: dict[str, Any] = Field(default_factory=dict)
    priority: int = Field(default=5, ge=1, le=9)
    trigger: str = "manual"


class RunPatch(BaseModel):
    priority: int | None = Field(default=None, ge=1, le=9)
    params: dict[str, Any] | None = None


# --------------------------------------------------------------------------- #
# 序列化 / 工具
# --------------------------------------------------------------------------- #
def run_out(run: Run, project_name: str = "") -> dict[str, Any]:
    return {
        "id": run.id,
        "projectId": run.project_id,
        "projectName": project_name,
        "taskId": run.task_id,
        "workflowId": run.workflow_id,
        "workflowVersion": run.workflow_version,
        "status": run.status,
        "trigger": run.trigger,
        "priority": run.priority,
        "params": run.params or {},
        "stats": run.stats or {},
        "error": run.error,
        "cancelRequested": run.cancel_requested,
        "workerId": run.worker_id,
        "createdBy": run.created_by,
        "createdAt": run.created_at,
        "startedAt": run.started_at,
        "finishedAt": run.finished_at,
        "heartbeatAt": run.heartbeat_at,
        "durationMs": run.duration_ms,
    }


def get_run(db: Session, tenant_id: str, run_id: str) -> Run:
    run = db.get(Run, run_id)
    if run is None or run.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "运行不存在")
    return run


def _project(db: Session, tenant_id: str, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.tenant_id != tenant_id or project.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "项目不存在")
    return project


def _create_run(
    db: Session,
    *,
    project: Project,
    user_id: str,
    params: dict[str, Any],
    priority: int,
    trigger: str,
    checkpoint: dict[str, Any] | None = None,
    resume_of: str | None = None,
) -> Run:
    workflow = db.get(Workflow, project.workflow_id) if project.workflow_id else None
    graph = dict(workflow.graph or {}) if workflow is not None else {}
    if not graph.get("nodes"):
        raise HTTPException(status.HTTP_409_CONFLICT, "项目工作流为空，请先配置节点")

    merged_params = dict(params or {})
    if resume_of:
        merged_params.setdefault("resume_of", resume_of)

    run = Run(
        tenant_id=project.tenant_id,
        project_id=project.id,
        workflow_id=workflow.id if workflow else None,
        workflow_version=workflow.version if workflow else 1,
        graph_snapshot=graph,
        status="queued",
        trigger=trigger,
        priority=max(1, min(9, int(priority))),
        params=merged_params,
        checkpoint=checkpoint or {},
        created_by=user_id,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    task = enqueue(
        db,
        tenant_id=project.tenant_id,
        project_id=project.id,
        kind="run",
        payload={"run_id": run.id, "resume": bool(resume_of), "resume_of": resume_of or ""},
        priority=run.priority,
        run_id=run.id,
        created_by=user_id,
    )
    run.task_id = task.id
    db.commit()
    return run


# --------------------------------------------------------------------------- #
# 创建 / 列表
# --------------------------------------------------------------------------- #
@router.post("", status_code=status.HTTP_201_CREATED, summary="触发一次运行")
def create_run(
    body: RunIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = _project(db, user.tenant_id, body.project_id)
    if project.status == "paused":
        raise HTTPException(status.HTTP_409_CONFLICT, "项目已暂停，无法运行")
    active = db.execute(
        select(func.count(Run.id)).where(
            Run.tenant_id == user.tenant_id,
            Run.project_id == project.id,
            Run.status.in_(ACTIVE),
        )
    ).scalar()
    if int(active or 0) >= 3:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "该项目已有 3 个运行中的任务")

    run = _create_run(
        db,
        project=project,
        user_id=user.user_id,
        params=body.params,
        priority=body.priority,
        trigger=body.trigger if body.trigger in ("manual", "schedule", "api") else "manual",
    )
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="run.create",
        resource_type="run",
        resource_id=run.id,
        detail={"project": project.id, "trigger": run.trigger},
        **client_meta(request),
    )
    return run_out(run, project.name)


@router.get("", summary="运行列表")
def list_runs(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    project_id: str | None = Query(default=None),
    status_: str | None = Query(default=None, alias="status"),
    trigger: str | None = Query(default=None),
    active: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    cond = [Run.tenant_id == user.tenant_id]
    if project_id:
        cond.append(Run.project_id == project_id)
    if status_:
        cond.append(Run.status == status_)
    if trigger:
        cond.append(Run.trigger == trigger)
    if active:
        cond.append(Run.status.in_(ACTIVE))

    total = int(db.execute(select(func.count(Run.id)).where(*cond)).scalar() or 0)
    rows = db.execute(
        select(Run, Project.name)
        .join(Project, Project.id == Run.project_id, isouter=True)
        .where(*cond)
        .order_by(Run.created_at.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return {
        "total": total,
        "page": page,
        "size": size,
        "items": [run_out(run, name or "") for run, name in rows],
    }


@router.get("/summary", summary="运行状态汇总")
def runs_summary(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    project_id: str | None = Query(default=None),
) -> dict[str, Any]:
    cond = [Run.tenant_id == user.tenant_id]
    if project_id:
        cond.append(Run.project_id == project_id)
    rows = db.execute(select(Run.status, func.count(Run.id)).where(*cond).group_by(Run.status)).all()
    counts = {s: int(c) for s, c in rows}
    duration = db.execute(
        select(func.avg(Run.duration_ms)).where(
            *cond, Run.status.in_(TERMINAL), Run.duration_ms > 0
        )
    ).scalar()
    return {
        "counts": counts,
        "total": sum(counts.values()),
        "active": sum(counts.get(s, 0) for s in ACTIVE),
        "avgDurationMs": int(duration or 0),
    }


# --------------------------------------------------------------------------- #
# 详情与操作
# --------------------------------------------------------------------------- #
@router.get("/{run_id}", summary="运行详情")
def read_run(run_id: str, user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    project = db.get(Project, run.project_id)
    data = run_out(run, project.name if project else "")
    data["logs"] = run.logs or {}
    data["checkpoint"] = {
        "pages": (run.checkpoint or {}).get("pages", 0),
        "nodeStatus": (run.checkpoint or {}).get("node_status", {}),
        "updatedAt": (run.checkpoint or {}).get("updated_at", ""),
        "hasResumePoint": bool((run.checkpoint or {}).get("state")),
    }
    data["nodeCount"] = len((run.graph_snapshot or {}).get("nodes") or [])
    if run.task_id:
        task = db.get(Task, run.task_id)
        if task is not None:
            data["task"] = {
                "id": task.id,
                "status": task.status,
                "attempts": task.attempts,
                "maxAttempts": task.max_attempts,
                "nextRunAt": task.next_run_at,
                "lastError": task.last_error,
                "errorClass": task.error_class,
            }
    return data


@router.patch("/{run_id}", summary="调整运行参数/优先级")
def patch_run(
    run_id: str,
    body: RunPatch,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    if run.status in TERMINAL:
        raise HTTPException(status.HTTP_409_CONFLICT, "运行已结束，无法调整")
    if body.priority is not None:
        run.priority = body.priority
        if run.task_id:
            task = db.get(Task, run.task_id)
            if task is not None:
                task.priority = body.priority
    if body.params is not None:
        merged = dict(run.params or {})
        merged.update(body.params)
        run.params = merged
    db.commit()
    return run_out(run)


@router.post("/{run_id}/cancel", summary="取消运行")
def cancel_run(
    run_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    if run.status in TERMINAL:
        return {"canceled": False, "status": run.status, "reason": "运行已结束"}
    run.cancel_requested = True
    if run.status == "queued":
        run.status = "canceled"
        run.finished_at = utcnow()
    db.commit()
    affected = cancel_tasks(db, user.tenant_id, run_id=run.id)
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="run.cancel",
        resource_type="run",
        resource_id=run.id,
        detail={"tasks": affected},
        **client_meta(request),
    )
    db.refresh(run)
    return {"canceled": True, "status": run.status, "tasks": affected}


@router.post("/{run_id}/retry", status_code=status.HTTP_201_CREATED, summary="重跑（新运行）")
def retry_run(
    run_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    project = _project(db, user.tenant_id, run.project_id)
    if run.status not in TERMINAL:
        raise HTTPException(status.HTTP_409_CONFLICT, "运行尚未结束，无需重跑")
    new_run = _create_run(
        db,
        project=project,
        user_id=user.user_id,
        params=dict(run.params or {}),
        priority=run.priority,
        trigger="manual",
    )
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="run.retry",
        resource_type="run",
        resource_id=new_run.id,
        detail={"source": run.id},
        **client_meta(request),
    )
    return run_out(new_run, project.name)


@router.post("/{run_id}/resume", status_code=status.HTTP_201_CREATED, summary="断点续跑")
def resume_run(
    run_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    project = _project(db, user.tenant_id, run.project_id)
    checkpoint = dict(run.checkpoint or {})
    if not checkpoint:
        raise HTTPException(status.HTTP_409_CONFLICT, "该运行没有可用断点")
    new_run = _create_run(
        db,
        project=project,
        user_id=user.user_id,
        params=dict(run.params or {}),
        priority=run.priority,
        trigger="manual",
        checkpoint=checkpoint,
        resume_of=run.id,
    )
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="run.resume",
        resource_type="run",
        resource_id=new_run.id,
        detail={"source": run.id, "pages": checkpoint.get("pages", 0)},
        **client_meta(request),
    )
    return run_out(new_run, project.name)


@router.delete("/{run_id}", summary="删除运行记录")
def delete_run(
    run_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    if run.status in ACTIVE:
        raise HTTPException(status.HTTP_409_CONFLICT, "运行中，请先取消")
    if run.task_id:
        task = db.get(Task, run.task_id)
        if task is not None:
            db.delete(task)
    for event in db.execute(select(RunEvent).where(RunEvent.run_id == run.id)).scalars().all():
        db.delete(event)
    db.delete(run)
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="run.delete",
        resource_type="run",
        resource_id=run_id,
        **client_meta(request),
    )
    return {"deleted": run_id}


# --------------------------------------------------------------------------- #
# 事件 / 日志 / 断点 / 结果
# --------------------------------------------------------------------------- #
@router.get("/{run_id}/events", summary="运行事件（增量轮询）")
def run_events(
    run_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    after_id: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
    level: str | None = Query(default=None),
) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    cond = [RunEvent.run_id == run.id, RunEvent.id > after_id]
    if level:
        cond.append(RunEvent.level == level)
    rows = db.execute(
        select(RunEvent).where(*cond).order_by(RunEvent.id.asc()).limit(limit)
    ).scalars().all()
    return {
        "runId": run.id,
        "status": run.status,
        "lastId": rows[-1].id if rows else after_id,
        "items": [
            {
                "id": e.id,
                "level": e.level,
                "nodeId": e.node_id,
                "message": e.message,
                "data": e.data or {},
                "createdAt": e.created_at,
            }
            for e in rows
        ],
    }


@router.get("/{run_id}/logs", summary="运行日志快照")
def run_logs(run_id: str, user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    logs = run.logs or {}
    return {
        "runId": run.id,
        "status": run.status,
        "events": (logs.get("events") or [])[-200:],
        "nodes": (logs.get("nodes") or [])[-100:],
        "stats": run.stats or {},
        "error": run.error,
    }


@router.get("/{run_id}/checkpoint", summary="运行断点")
def run_checkpoint(run_id: str, user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    checkpoint = run.checkpoint or {}
    return {
        "runId": run.id,
        "pages": checkpoint.get("pages", 0),
        "nodeStatus": checkpoint.get("node_status", {}),
        "processedUrls": len(checkpoint.get("processed_urls") or []),
        "seenKeys": len(checkpoint.get("seen_keys") or []),
        "cursors": checkpoint.get("cursors", {}),
        "updatedAt": checkpoint.get("updated_at", ""),
        "resumable": bool(checkpoint),
    }


@router.get("/{run_id}/records", summary="该运行产生的记录")
def run_records(
    run_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    run = get_run(db, user.tenant_id, run_id)
    cond = [Record.run_id == run.id, Record.tenant_id == user.tenant_id, Record.is_current.is_(True)]
    total = int(db.execute(select(func.count(Record.id)).where(*cond)).scalar() or 0)
    rows = db.execute(
        select(Record)
        .where(*cond)
        .order_by(Record.collected_at.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).scalars().all()
    return {
        "total": total,
        "page": page,
        "size": size,
        "items": [
            {
                "id": rec.id,
                "uniqueKey": rec.unique_key,
                "sourceUrl": rec.source_url,
                "changeType": rec.change_type,
                "version": rec.version,
                "collectedAt": rec.collected_at,
                "data": rec.data or {},
            }
            for rec in rows
        ],
    }
