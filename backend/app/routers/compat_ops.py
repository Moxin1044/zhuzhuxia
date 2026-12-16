"""业务路由（项目 / 工作流 / 运行 / 定时）：与前端契约一一对应。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete as sa_delete, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import (
    Principal,
    ensure_project_access,
    get_principal,
    project_owner_filter,
    require_role,
    visible_project_ids,
)
from ..engine.workflow import validate_graph
from ..models import Project, Record, Run, RunEvent, Schedule, Task, Workflow, WorkflowRevision
from ..services.audit import write_audit
from ..tasks import queue as task_queue
from ..tasks.scheduler import compute_next, create_run_for_schedule, validate_cron

router = APIRouter(tags=["业务"])

operator = require_role("operator")


def _project(db: Session, principal: Principal, project_id: str) -> Project:
    # 租户内再按创建人隔离：非管理员打不开别人的项目
    return ensure_project_access(db, principal, project_id)


def _local_iso(dt, tz: str):
    """UTC naive → 带偏移的本地 ISO 字符串（例如 2026-12-14T14:00:00+08:00）。"""
    if dt is None:
        return None
    from datetime import timezone as _tz
    from zoneinfo import ZoneInfo

    try:
        zone = ZoneInfo(tz or "Asia/Shanghai")
    except Exception:
        zone = ZoneInfo("Asia/Shanghai")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_tz.utc)
    return dt.astimezone(zone).isoformat()


def _pdict(p: Project) -> dict[str, Any]:
    return {
        "id": p.id,
        "tenant_id": p.tenant_id,
        "name": p.name,
        "description": p.description,
        "engine": p.engine,
        "workflow_id": p.workflow_id,
        "status": p.status,
        "config": p.config or {},
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


def _wfdict(w: Workflow) -> dict[str, Any]:
    return {
        "id": w.id,
        "project_id": w.project_id,
        "name": w.name,
        "version": w.version,
        "graph": w.graph or {"nodes": [], "edges": []},
        "updated_at": w.updated_at,
    }


def _default_graph(url: str = "https://books.toscrape.com/catalogue/page-1.html") -> dict:
    return {
        "nodes": [
            {"id": "start", "type": "flow.start", "name": "开始", "config": {"url": url}, "position": {"x": 80, "y": 220}},
            {"id": "fetch", "type": "http.request", "name": "HTTP 请求", "config": {"url": "{{vars.next_url}}", "method": "GET"}, "position": {"x": 340, "y": 220}},
            {"id": "extract", "type": "extract.list", "name": "列表提取", "config": {"container": "article", "fields": [{"name": "title", "selector": "h2", "kind": "css"}]}, "position": {"x": 600, "y": 220}},
            {"id": "page", "type": "paginate", "name": "自动翻页", "config": {"mode": "auto", "max_pages": 3}, "position": {"x": 860, "y": 220}},
            {"id": "store", "type": "data.store", "name": "保存数据", "config": {"policy": {"unique_fields": ["title"]}}, "position": {"x": 1120, "y": 220}},
            {"id": "end", "type": "flow.end", "name": "结束", "config": {}, "position": {"x": 1380, "y": 220}},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "fetch"},
            {"id": "e2", "source": "fetch", "target": "extract", "sourceHandle": "success"},
            {"id": "e3", "source": "extract", "target": "page"},
            {"id": "e4", "source": "page", "target": "store", "sourceHandle": "done"},
            {"id": "e5", "source": "page", "target": "fetch", "sourceHandle": "has_next"},
            {"id": "e6", "source": "store", "target": "end"},
        ],
    }


# --------------------------------------------------------------------------- #
# 项目
# --------------------------------------------------------------------------- #
@router.get("/projects")
def list_projects(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    q = select(Project).where(Project.tenant_id == principal.tenant_id, Project.deleted_at.is_(None))
    flt = project_owner_filter(principal)
    if flt is not None:
        q = q.where(flt)
    rows = db.execute(q.order_by(Project.created_at.asc())).scalars().all()
    return [_pdict(p) for p in rows]


@router.post("/projects")
def create_project(
    payload: dict,
    principal: Principal = Depends(operator),
    db: Session = Depends(get_db),
):
    name = (payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="项目名称必填")
    # 唯一约束包含软删除的记录，所以这里不能只看 undeleted 的，
    # 否则删过的项目会占着名字，再建同名就直接 500。
    exists = db.execute(
        select(Project).where(Project.tenant_id == principal.tenant_id, Project.name == name)
    ).scalars().first()
    if exists is not None:
        if exists.deleted_at is None:
            raise HTTPException(status_code=409, detail="项目名称已存在")
        # 软删除的旧项目让出名字
        exists.name = f"{name}#deleted-{exists.id[:6]}"
        db.flush()
    config = dict(payload.get("config") or {})
    # 前端把起始地址放在 config.start_url，这里兼容顶层写法，避免默认图跑偏
    start_url = payload.get("start_url") or config.get("start_url") or ""
    if start_url:
        config["start_url"] = start_url
    project = Project(
        tenant_id=principal.tenant_id,
        name=name,
        description=payload.get("description") or "",
        engine=payload.get("engine") or "http",
        config=config,
        status="active",
        created_by=principal.user_id,
    )
    db.add(project)
    db.flush()
    workflow = Workflow(
        tenant_id=principal.tenant_id,
        project_id=project.id,
        name=f"{name} 工作流",
        version=1,
        graph=_default_graph(start_url or "https://books.toscrape.com/catalogue/page-1.html"),
        created_by=principal.user_id,
    )
    db.add(workflow)
    db.flush()
    project.workflow_id = workflow.id
    db.add(
        WorkflowRevision(
            workflow_id=workflow.id,
            tenant_id=principal.tenant_id,
            version=1,
            graph=workflow.graph,
            note="初始化",
            created_by=principal.user_id,
        )
    )
    db.commit()
    db.refresh(project)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="project.create",
        resource_type="project",
        resource_id=project.id,
        detail={"name": name},
        actor=principal.user.username,
    )
    return _pdict(project)


@router.get("/projects/{project_id}")
def get_project(project_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return _pdict(_project(db, principal, project_id))


@router.patch("/projects/{project_id}")
def update_project(
    project_id: str,
    payload: dict,
    principal: Principal = Depends(operator),
    db: Session = Depends(get_db),
):
    project = _project(db, principal, project_id)
    if "config" in payload and isinstance(payload["config"], dict):
        merged = dict(project.config or {})
        merged.update(payload["config"])
        project.config = merged
    for key in ("name", "description", "engine", "status"):
        if key in payload and payload[key] is not None:
            setattr(project, key, payload[key])
    project.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(project)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="project.update",
        resource_type="project",
        resource_id=project.id,
        detail={"fields": list(payload.keys())},
        actor=principal.user.username,
    )
    return _pdict(project)


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    project = _project(db, principal, project_id)
    project.deleted_at = datetime.utcnow()
    project.status = "archived"
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="project.delete",
        resource_type="project",
        resource_id=project.id,
        actor=principal.user.username,
    )
    return {"ok": True}


@router.get("/projects/{project_id}/stats")
def project_stats(project_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    project = _project(db, principal, project_id)
    records = db.execute(
        select(func.count(Record.id)).where(Record.tenant_id == principal.tenant_id, Record.project_id == project.id)
    ).scalar() or 0
    runs = dict(
        db.execute(select(Run.status, func.count(Run.id)).where(Run.project_id == project.id).group_by(Run.status)).all()
    )
    last = db.execute(
        select(Run).where(Run.project_id == project.id).order_by(Run.created_at.desc()).limit(1)
    ).scalars().first()
    return {
        "project": {"id": project.id, "name": project.name, "status": project.status, "engine": project.engine},
        "records": records,
        "runs": runs,
        "lastRun": {
            "id": last.id,
            "status": last.status,
            "created_at": last.created_at,
            "stats": last.stats or {},
        }
        if last
        else None,
    }


# --------------------------------------------------------------------------- #
# 工作流
# --------------------------------------------------------------------------- #
@router.get("/projects/{project_id}/workflow")
def get_workflow(project_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    project = _project(db, principal, project_id)
    workflow = db.get(Workflow, project.workflow_id) if project.workflow_id else None
    if workflow is None:
        workflow = db.execute(
            select(Workflow).where(Workflow.project_id == project.id).order_by(Workflow.updated_at.desc()).limit(1)
        ).scalars().first()
    if workflow is None:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return _wfdict(workflow)


@router.put("/projects/{project_id}/workflow")
def save_workflow(
    project_id: str,
    payload: dict,
    principal: Principal = Depends(operator),
    db: Session = Depends(get_db),
):
    project = _project(db, principal, project_id)
    graph = payload.get("graph") or {}
    errors = validate_graph(graph)
    if errors:
        raise HTTPException(status_code=400, detail={"message": "工作流不合法", "errors": errors})
    workflow = db.get(Workflow, project.workflow_id) if project.workflow_id else None
    if workflow is None:
        workflow = Workflow(
            tenant_id=principal.tenant_id,
            project_id=project.id,
            name=payload.get("name") or "workflow",
            version=1,
            graph=graph,
            created_by=principal.user_id,
        )
        db.add(workflow)
        db.flush()
        project.workflow_id = workflow.id
    else:
        if (workflow.graph or {}) != graph:
            workflow.version = (workflow.version or 1) + 1
        workflow.name = payload.get("name") or workflow.name
        workflow.graph = graph
        workflow.updated_at = datetime.utcnow()
    db.add(
        WorkflowRevision(
            workflow_id=workflow.id,
            tenant_id=principal.tenant_id,
            version=workflow.version,
            graph=graph,
            note=payload.get("note") or "",
            created_by=principal.user_id,
        )
    )
    db.commit()
    db.refresh(workflow)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="workflow.save",
        resource_type="workflow",
        resource_id=workflow.id,
        detail={"version": workflow.version, "nodes": len(graph.get("nodes", []))},
        actor=principal.user.username,
    )
    return _wfdict(workflow)


@router.get("/projects/{project_id}/workflow/revisions")
def workflow_revisions(project_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    project = _project(db, principal, project_id)
    rows = db.execute(
        select(WorkflowRevision)
        .where(
            WorkflowRevision.tenant_id == principal.tenant_id,
            WorkflowRevision.workflow_id == project.workflow_id,
        )
        .order_by(WorkflowRevision.version.desc())
        .limit(50)
    ).scalars().all()
    return [
        {"id": r.id, "version": r.version, "note": r.note, "created_at": r.created_at, "nodes": len((r.graph or {}).get("nodes", []))}
        for r in rows
    ]


@router.post("/projects/{project_id}/workflow/validate")
def validate_workflow(project_id: str, payload: dict, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _project(db, principal, project_id)
    errors = validate_graph(payload.get("graph") or {})
    return {"valid": not errors, "errors": errors}


# --------------------------------------------------------------------------- #
# 运行
# --------------------------------------------------------------------------- #
def _rdict(run: Run, project_name: str = "") -> dict[str, Any]:
    return {
        "id": run.id,
        "project_id": run.project_id,
        "project_name": project_name,
        "status": run.status,
        "priority": run.priority,
        "trigger": run.trigger,
        "stats": run.stats or {},
        "error": run.error or "",
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "duration_ms": run.duration_ms or 0,
        "checkpoint": run.checkpoint or {},
    }


@router.post("/projects/{project_id}/runs")
def create_run(
    project_id: str,
    payload: dict | None = None,
    principal: Principal = Depends(operator),
    db: Session = Depends(get_db),
):
    payload = payload or {}
    project = _project(db, principal, project_id)
    workflow = db.get(Workflow, project.workflow_id) if project.workflow_id else None
    if workflow is None:
        raise HTTPException(status_code=400, detail="项目还没有工作流")
    errors = validate_graph(workflow.graph)
    if errors:
        raise HTTPException(status_code=400, detail={"message": "工作流不合法", "errors": errors})
    priority = max(1, min(9, int(payload.get("priority") or 5)))
    run = Run(
        tenant_id=principal.tenant_id,
        project_id=project.id,
        workflow_id=workflow.id,
        workflow_version=workflow.version,
        graph_snapshot=workflow.graph,
        status="queued",
        trigger=payload.get("trigger") or "manual",
        priority=priority,
        params=payload.get("params") or {},
        created_by=principal.user_id,
    )
    db.add(run)
    db.flush()
    task = task_queue.enqueue(
        db,
        tenant_id=principal.tenant_id,
        project_id=project.id,
        kind="run",
        payload={"run_id": run.id, "params": payload.get("params") or {}},
        priority=priority,
        run_id=run.id,
        max_attempts=3,
        created_by=principal.user_id,
    )
    run.task_id = task.id
    db.commit()
    db.refresh(run)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="run.create",
        resource_type="run",
        resource_id=run.id,
        detail={"project": project.name, "priority": priority},
        actor=principal.user.username,
    )
    return _rdict(run, project.name)


@router.get("/projects/{project_id}/runs")
def list_project_runs(
    project_id: str,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    project = _project(db, principal, project_id)
    rows = db.execute(
        select(Run).where(Run.project_id == project_id, Run.tenant_id == principal.tenant_id)
        .order_by(Run.created_at.desc(), Run.id.desc()).offset(offset).limit(limit)
    ).scalars().all()
    return [_rdict(r, project.name) for r in rows]


@router.get("/runs")
def list_runs(
    limit: int = Query(50, ge=1, le=200),
    status: str | None = None,
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    q = select(Run).where(Run.tenant_id == principal.tenant_id)
    scope = visible_project_ids(principal)
    if scope is not None:
        q = q.where(Run.project_id.in_(scope))
    if status:
        q = q.where(Run.status == status)
    rows = db.execute(q.order_by(Run.created_at.desc(), Run.id.desc()).offset(offset).limit(limit)).scalars().all()
    pids = {r.project_id for r in rows if r.project_id}
    names = {}
    if pids:
        names = {p.id: p.name for p in db.execute(select(Project).where(Project.id.in_(pids))).scalars()}
    return [_rdict(r, names.get(r.project_id, "")) for r in rows]


@router.get("/runs/{run_id}")
def get_run(run_id: str, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    run = db.get(Run, run_id)
    if run is None or run.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="任务不存在")
    scope = visible_project_ids(principal)
    if scope is not None:
        allowed = set(db.execute(scope).scalars().all())
        if run.project_id not in allowed:
            raise HTTPException(status_code=404, detail="任务不存在")
    events = db.execute(
        select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.id.desc()).limit(200)
    ).scalars().all()
    proj = db.get(Project, run.project_id)
    data = _rdict(run, proj.name if proj else "")
    data.update(
        {
            "graph": run.graph_snapshot or {},
            "logs": run.logs or {},
            "worker_id": run.worker_id,
            "events": [
                {"id": e.id, "level": e.level, "node": e.node_id, "message": e.message, "data": e.data, "created_at": e.created_at}
                for e in reversed(events)
            ],
        }
    )
    return data


@router.delete("/runs/{run_id}")
def delete_run(run_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    """删除一条已结束的运行记录（及其事件日志），运行中/排队中的先取消再删。"""
    run = db.get(Run, run_id)
    if not run or run.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="任务不存在")
    if run.status in ("queued", "running"):
        raise HTTPException(status_code=400, detail="运行中的任务不能删除，请先取消")
    proj = db.get(Project, run.project_id)
    if proj is not None and proj.deleted_at is None:
        _project(db, principal, run.project_id)
    elif not principal.allows("admin"):
        # 软删除项目的运行记录允许清理：非管理员仍只能删除自己项目/自己发起的运行
        owner = proj.created_by if proj is not None else None
        if owner != principal.user_id and run.created_by != principal.user_id:
            raise HTTPException(status_code=404, detail="任务不存在")
    if run.task_id:
        task = db.get(Task, run.task_id)
        if task is not None:
            db.delete(task)
    db.execute(sa_delete(RunEvent).where(RunEvent.run_id == run.id))
    db.delete(run)
    db.commit()
    return {"ok": True, "id": run_id}


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    run = db.get(Run, run_id)
    if run is None or run.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="任务不存在")
    _project(db, principal, run.project_id)
    run.cancel_requested = True
    if run.status in ("queued", "pending"):
        run.status = "canceled"
        run.finished_at = datetime.utcnow()
    count = task_queue.cancel(db, principal.tenant_id, run_id=run.id)
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="run.cancel",
        resource_type="run",
        resource_id=run.id,
        detail={"tasks": count},
        actor=principal.user.username,
    )
    return {"ok": True, "canceled_tasks": count, "note": "Worker 会在下一个节点前停止并清理浏览器上下文"}


@router.post("/runs/{run_id}/retry")
def retry_run(run_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    run = db.get(Run, run_id)
    if run is None or run.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="任务不存在")
    _project(db, principal, run.project_id)
    new_run = Run(
        tenant_id=run.tenant_id,
        project_id=run.project_id,
        workflow_id=run.workflow_id,
        workflow_version=run.workflow_version,
        graph_snapshot=run.graph_snapshot,
        status="queued",
        trigger="manual",
        priority=run.priority,
        params=run.params,
        created_by=principal.user_id,
    )
    db.add(new_run)
    db.flush()
    task = task_queue.enqueue(
        db,
        tenant_id=run.tenant_id,
        project_id=run.project_id,
        kind="run",
        payload={"retry_of": run.id},
        priority=run.priority,
        run_id=new_run.id,
        created_by=principal.user_id,
    )
    new_run.task_id = task.id
    db.commit()
    db.refresh(new_run)
    return _rdict(new_run)


@router.get("/tasks")
def list_tasks(
    status: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    q = select(Task).where(Task.tenant_id == principal.tenant_id)
    scope = visible_project_ids(principal)
    if scope is not None:
        q = q.where(Task.project_id.in_(scope))
    if status:
        q = q.where(Task.status == status)
    rows = db.execute(q.order_by(Task.created_at.desc(), Task.id.desc()).offset(offset).limit(limit)).scalars().all()
    return [
        {
            "id": t.id,
            "project_id": t.project_id,
            "run_id": t.run_id,
            "status": t.status,
            "priority": t.priority,
            "attempts": t.attempts,
            "max_attempts": t.max_attempts,
            "error_class": t.error_class,
            "last_error": t.last_error,
            "created_at": t.created_at,
        }
        for t in rows
    ]


@router.get("/queue/stats")
def queue_stats(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return task_queue.queue_stats(db, principal.tenant_id)


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if task is None or task.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="任务不存在")
    _project(db, principal, task.project_id)
    return {"ok": True, "canceled": task_queue.cancel(db, principal.tenant_id, task_id=task.id)}


@router.post("/tasks/{task_id}/retry")
def retry_task(task_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if task is None or task.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="任务不存在")
    _project(db, principal, task.project_id)
    task.status = "queued"
    task.next_run_at = datetime.utcnow()
    task.attempts = 0
    task.lease_until = None
    db.commit()
    return {"ok": True, "status": task.status}


# --------------------------------------------------------------------------- #
# 定时
# --------------------------------------------------------------------------- #
def _sdict(s: Schedule) -> dict[str, Any]:
    return {
        "id": s.id,
        "project_id": s.project_id,
        "name": s.name,
        "cron": s.cron,
        "timezone": s.timezone,
        "enabled": s.enabled,
        "params": s.params or {},
        "priority": s.priority,
        "max_runs": s.max_runs,
        "run_count": s.run_count,
        # 库里存的是 UTC naive，直接返回会被前端当成本地时间显示（差 8 小时）。
        # 这里统一转成调度自己的时区并带上偏移，前端解析就不会错。
        "next_run_at": _local_iso(s.next_run_at, s.timezone),
        "last_run_at": _local_iso(s.last_run_at, s.timezone),
        "last_status": s.last_status,
        "last_run_id": s.last_run_id,
        "created_at": _local_iso(s.created_at, s.timezone),
    }


@router.get("/schedules")
def list_schedules(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    q = select(Schedule).where(Schedule.tenant_id == principal.tenant_id)
    scope = visible_project_ids(principal)
    if scope is not None:
        q = q.where(Schedule.project_id.in_(scope))
    rows = db.execute(q.order_by(Schedule.created_at.desc())).scalars().all()
    return [_sdict(s) for s in rows]


@router.get("/schedules/validate/cron")
def validate_cron_endpoint(cron: str, timezone: str = "Asia/Shanghai"):
    ok = validate_cron(cron)
    result = {"valid": ok, "cron": cron, "timezone": timezone}
    if ok:
        result["next_run_at"] = compute_next(cron, timezone).isoformat(sep=" ")
    return result


@router.post("/schedules")
def create_schedule(payload: dict, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    project = _project(db, principal, payload.get("project_id") or "")
    cron = payload.get("cron") or "0 3 * * *"
    if not validate_cron(cron):
        raise HTTPException(status_code=400, detail=f"Cron 表达式无效: {cron}")
    tz = payload.get("timezone") or "Asia/Shanghai"
    sch = Schedule(
        tenant_id=principal.tenant_id,
        project_id=project.id,
        name=payload.get("name") or f"{project.name} 定时任务",
        cron=cron,
        timezone=tz,
        enabled=bool(payload.get("enabled", True)),
        params=payload.get("params") or {},
        priority=int(payload.get("priority") or 5),
        max_runs=int(payload.get("max_runs") or 0),
        created_by=principal.user_id,
        next_run_at=compute_next(cron, tz),
    )
    db.add(sch)
    db.commit()
    db.refresh(sch)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="schedule.create",
        resource_type="schedule",
        resource_id=sch.id,
        detail={"cron": cron},
        actor=principal.user.username,
    )
    return _sdict(sch)


@router.patch("/schedules/{schedule_id}")
def update_schedule(schedule_id: str, payload: dict, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    sch = db.get(Schedule, schedule_id)
    if sch is None or sch.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="定时任务不存在")
    _project(db, principal, sch.project_id)
    if payload.get("cron") and not validate_cron(payload["cron"]):
        raise HTTPException(status_code=400, detail="Cron 表达式无效")
    for key in ("name", "cron", "timezone", "enabled", "params", "priority", "max_runs"):
        if key in payload and payload[key] is not None:
            setattr(sch, key, payload[key])
    sch.next_run_at = compute_next(sch.cron, sch.timezone) if sch.enabled else None
    db.commit()
    db.refresh(sch)
    return _sdict(sch)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    sch = db.get(Schedule, schedule_id)
    if sch is None or sch.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="定时任务不存在")
    # 项目被删掉后剩下的调度是孤儿，允许直接清理；
    # 项目还在但属于别人时照旧拒绝。
    proj = db.get(Project, sch.project_id)
    if proj is not None and proj.deleted_at is None:
        _project(db, principal, sch.project_id)
    elif proj is not None:
        flt = project_owner_filter(principal)
        if flt is not None and proj.created_by != principal.user_id:
            raise HTTPException(status_code=404, detail="定时任务不存在")
    db.delete(sch)
    db.commit()
    return {"ok": True}


@router.post("/schedules/{schedule_id}/run-now")
def run_schedule_now(schedule_id: str, principal: Principal = Depends(operator), db: Session = Depends(get_db)):
    sch = db.get(Schedule, schedule_id)
    if sch is None or sch.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="定时任务不存在")
    _project(db, principal, sch.project_id)
    run = create_run_for_schedule(db, sch, trigger="manual")
    sch.last_run_at = datetime.utcnow()
    sch.last_status = "triggered-manual"
    db.commit()
    return {"ok": True, "run_id": run.id}
