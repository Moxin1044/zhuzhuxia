"""项目路由：项目 CRUD、工作流图、版本、选择器预设、项目统计。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..engine.workflow import validate_graph
from ..models import (
    Project,
    Record,
    Run,
    SelectorPreset,
    Workflow,
    WorkflowRevision,
    utcnow,
)
from ..services.audit import write_audit
from .system import AdminUser, CurrentUserDep, client_meta


router = APIRouter(prefix="/projects", tags=["projects"])

ENGINES = ("http", "browser", "scrapy", "plugin")
STATUSES = ("draft", "active", "paused")


# --------------------------------------------------------------------------- #
# 载荷
# --------------------------------------------------------------------------- #
class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    engine: str = "http"
    status: str = "draft"
    config: dict[str, Any] = Field(default_factory=dict)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = None
    engine: str | None = None
    status: str | None = None
    config: dict[str, Any] | None = None


class GraphIn(BaseModel):
    graph: dict[str, Any] = Field(default_factory=dict)
    name: str = "workflow"
    note: str = ""


class SelectorPresetIn(BaseModel):
    name: str = ""
    url: str = ""
    kind: str = "css"
    selector: str = ""
    field: str = ""
    sample: dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------- #
# 序列化
# --------------------------------------------------------------------------- #
def project_out(p: Project, *, detail: bool = False) -> dict[str, Any]:
    data = {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "engine": p.engine,
        "status": p.status,
        "workflowId": p.workflow_id,
        "createdAt": p.created_at,
        "updatedAt": p.updated_at,
        "config": p.config or {},
    }
    if detail:
        data["createdBy"] = p.created_by
        data["deletedAt"] = p.deleted_at
    return data


def _limits_of(config: dict[str, Any]) -> dict[str, int]:
    limits = (config or {}).get("limits") or {}
    return {
        "rpm": int(limits.get("rpm", settings.max_requests_per_minute_default)),
        "concurrency": int(limits.get("concurrency", settings.max_concurrency_default)),
        "maxPages": int(limits.get("max_pages", settings.max_pages_default)),
        "delayMs": int(limits.get("delay_ms", 300)),
        "maxItems": int(limits.get("max_items", 0)),
    }


def get_project(db: Session, tenant_id: str, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.tenant_id != tenant_id or project.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "项目不存在")
    return project


# --------------------------------------------------------------------------- #
# 项目 CRUD
# --------------------------------------------------------------------------- #
@router.get("", summary="项目列表")
def list_projects(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    q: str | None = Query(default=None, description="名称/描述模糊搜索"),
    engine: str | None = Query(default=None),
    status_: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
    order: str = Query(default="-updated_at"),
) -> dict[str, Any]:
    cond = [Project.tenant_id == user.tenant_id, Project.deleted_at.is_(None)]
    if q:
        like = f"%{q.strip()}%"
        cond.append(Project.name.ilike(like) | Project.description.ilike(like))
    if engine:
        cond.append(Project.engine == engine)
    if status_:
        cond.append(Project.status == status_)

    total = int(db.execute(select(func.count(Project.id)).where(*cond)).scalar() or 0)
    sort_col = {"name": Project.name, "created_at": Project.created_at, "updated_at": Project.updated_at}
    col = sort_col.get(order.lstrip("-"), Project.updated_at)
    stmt = (
        select(Project)
        .where(*cond)
        .order_by(col.desc() if order.startswith("-") else col.asc())
        .offset((page - 1) * size)
        .limit(size)
    )
    rows = db.execute(stmt).scalars().all()
    return {"total": total, "page": page, "size": size, "items": [project_out(p) for p in rows]}


@router.post("", status_code=status.HTTP_201_CREATED, summary="创建项目")
def create_project(
    body: ProjectIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.engine not in ENGINES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"引擎不支持: {body.engine}")
    if body.status not in STATUSES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"状态不支持: {body.status}")
    exists = db.execute(
        select(Project).where(
            Project.tenant_id == user.tenant_id,
            Project.name == body.name.strip(),
            Project.deleted_at.is_(None),
        )
    ).scalars().first()
    if exists is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "同名项目已存在")

    project = Project(
        tenant_id=user.tenant_id,
        name=body.name.strip(),
        description=body.description,
        engine=body.engine,
        status=body.status,
        config=body.config or {},
        created_by=user.user_id,
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    graph = {
        "nodes": [
            {"id": "start", "type": "flow.start", "config": {}},
            {"id": "fetch", "type": "http.request", "config": {"method": "GET", "url": ""}},
        ],
        "edges": [{"id": "e1", "source": "start", "target": "fetch"}],
    }
    workflow = Workflow(
        tenant_id=user.tenant_id,
        project_id=project.id,
        name=f"{project.name}-workflow",
        version=1,
        graph=graph,
        created_by=user.user_id,
    )
    db.add(workflow)
    db.commit()
    db.refresh(workflow)
    project.workflow_id = workflow.id
    db.add(
        WorkflowRevision(
            workflow_id=workflow.id,
            tenant_id=user.tenant_id,
            version=1,
            graph=graph,
            note="初始版本",
            created_by=user.user_id,
        )
    )
    db.commit()

    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="project.create",
        resource_type="project",
        resource_id=project.id,
        detail={"name": project.name, "engine": project.engine},
        **client_meta(request),
    )
    return project_out(project, detail=True)


@router.get("/{project_id}", summary="项目详情")
def read_project(project_id: str, user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    data = project_out(project, detail=True)
    data["limits"] = _limits_of(project.config or {})
    return data


@router.patch("/{project_id}", summary="更新项目")
def patch_project(
    project_id: str,
    body: ProjectPatch,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    changes = body.model_dump(exclude_none=True)
    if "engine" in changes and changes["engine"] not in ENGINES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"引擎不支持: {changes['engine']}")
    if "status" in changes and changes["status"] not in STATUSES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"状态不支持: {changes['status']}")
    if "name" in changes:
        name = changes["name"].strip()
        dup = db.execute(
            select(Project).where(
                Project.tenant_id == user.tenant_id,
                Project.name == name,
                Project.id != project.id,
                Project.deleted_at.is_(None),
            )
        ).scalars().first()
        if dup is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "同名项目已存在")
        changes["name"] = name
    if "config" in changes and changes["config"] is not None:
        merged = dict(project.config or {})
        merged.update(changes.pop("config"))
        project.config = merged
    for field, value in changes.items():
        setattr(project, field, value)
    project.updated_at = utcnow()
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="project.update",
        resource_type="project",
        resource_id=project.id,
        detail=body.model_dump(exclude_none=True),
        **client_meta(request),
    )
    return project_out(project, detail=True)


@router.delete("/{project_id}", summary="删除项目（软删除）")
def delete_project(
    project_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    project.deleted_at = utcnow()
    project.status = "paused"
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="project.delete",
        resource_type="project",
        resource_id=project.id,
        detail={"name": project.name},
        **client_meta(request),
    )
    return {"deleted": project.id}


@router.post("/{project_id}/duplicate", status_code=status.HTTP_201_CREATED, summary="复制项目")
def duplicate_project(
    project_id: str,
    user: AdminUser,
    request: Request,
    db: Session = Depends(get_db),
    name: str | None = Query(default=None),
) -> dict[str, Any]:
    source = get_project(db, user.tenant_id, project_id)
    new_name = (name or f"{source.name}-copy").strip()
    dup = db.execute(
        select(Project).where(
            Project.tenant_id == user.tenant_id,
            Project.name == new_name,
            Project.deleted_at.is_(None),
        )
    ).scalars().first()
    if dup is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "同名项目已存在")

    clone = Project(
        tenant_id=user.tenant_id,
        name=new_name,
        description=source.description,
        engine=source.engine,
        status="draft",
        config=dict(source.config or {}),
        created_by=user.user_id,
    )
    db.add(clone)
    db.commit()
    db.refresh(clone)

    graph: dict[str, Any] = {}
    if source.workflow_id:
        wf = db.get(Workflow, source.workflow_id)
        if wf is not None:
            graph = dict(wf.graph or {})
    workflow = Workflow(
        tenant_id=user.tenant_id,
        project_id=clone.id,
        name=f"{clone.name}-workflow",
        version=1,
        graph=graph,
        created_by=user.user_id,
    )
    db.add(workflow)
    db.commit()
    db.refresh(workflow)
    clone.workflow_id = workflow.id
    db.add(
        WorkflowRevision(
            workflow_id=workflow.id,
            tenant_id=user.tenant_id,
            version=1,
            graph=graph,
            note=f"复制自 {source.id}",
            created_by=user.user_id,
        )
    )
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="project.duplicate",
        resource_type="project",
        resource_id=clone.id,
        detail={"source": source.id},
        **client_meta(request),
    )
    return project_out(clone, detail=True)


# --------------------------------------------------------------------------- #
# 工作流
# --------------------------------------------------------------------------- #
def _ensure_workflow(db: Session, project: Project, user_id: str) -> Workflow:
    if project.workflow_id:
        wf = db.get(Workflow, project.workflow_id)
        if wf is not None:
            return wf
    wf = Workflow(
        tenant_id=project.tenant_id,
        project_id=project.id,
        name=f"{project.name}-workflow",
        version=1,
        graph={"nodes": [], "edges": []},
        created_by=user_id,
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    project.workflow_id = wf.id
    db.commit()
    return wf


@router.get("/{project_id}/workflow", summary="读取工作流图")
def get_workflow(project_id: str, user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    wf = _ensure_workflow(db, project, user.user_id)
    return {
        "id": wf.id,
        "projectId": wf.project_id,
        "name": wf.name,
        "version": wf.version,
        "graph": wf.graph or {},
        "updatedAt": wf.updated_at,
    }


@router.put("/{project_id}/workflow", summary="保存工作流图（自动生成版本）")
def put_workflow(
    project_id: str,
    body: GraphIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    errors = validate_graph(body.graph or {})
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "; ".join(errors))
    wf = _ensure_workflow(db, project, user.user_id)
    wf.graph = body.graph
    wf.name = body.name or wf.name
    wf.version += 1
    wf.updated_at = utcnow()
    db.add(
        WorkflowRevision(
            workflow_id=wf.id,
            tenant_id=user.tenant_id,
            version=wf.version,
            graph=body.graph,
            note=body.note or f"保存版本 v{wf.version}",
            created_by=user.user_id,
        )
    )
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="project.workflow.save",
        resource_type="workflow",
        resource_id=wf.id,
        detail={"version": wf.version, "nodes": len(body.graph.get("nodes") or [])},
        **client_meta(request),
    )
    return {"id": wf.id, "version": wf.version, "savedAt": wf.updated_at}


@router.get("/{project_id}/workflow/revisions", summary="工作流版本历史")
def workflow_revisions(
    project_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    wf = _ensure_workflow(db, project, user.user_id)
    rows = db.execute(
        select(WorkflowRevision)
        .where(WorkflowRevision.workflow_id == wf.id)
        .order_by(WorkflowRevision.version.desc())
        .limit(limit)
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "version": r.version,
                "note": r.note,
                "createdBy": r.created_by,
                "createdAt": r.created_at,
            }
            for r in rows
        ]
    }


@router.post("/{project_id}/workflow/validate", summary="校验工作流图")
def validate_workflow(
    project_id: str,
    body: GraphIn,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_project(db, user.tenant_id, project_id)
    errors = validate_graph(body.graph or {})
    return {"valid": not errors, "errors": errors}


# --------------------------------------------------------------------------- #
# 选择器预设
# --------------------------------------------------------------------------- #
@router.get("/{project_id}/selector-presets", summary="选择器预设列表")
def list_selector_presets(
    project_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    rows = db.execute(
        select(SelectorPreset)
        .where(SelectorPreset.project_id == project.id, SelectorPreset.tenant_id == user.tenant_id)
        .order_by(SelectorPreset.created_at.desc())
    ).scalars().all()
    return {
        "items": [
            {
                "id": s.id,
                "name": s.name,
                "url": s.url,
                "kind": s.kind,
                "selector": s.selector,
                "field": s.field,
                "sample": s.sample or {},
                "createdAt": s.created_at,
            }
            for s in rows
        ]
    }


@router.post(
    "/{project_id}/selector-presets",
    status_code=status.HTTP_201_CREATED,
    summary="新增选择器预设",
)
def create_selector_preset(
    project_id: str,
    body: SelectorPresetIn,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    if body.kind not in ("css", "xpath", "jsonpath"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "kind 仅支持 css/xpath/jsonpath")
    preset = SelectorPreset(
        tenant_id=user.tenant_id,
        project_id=project.id,
        name=body.name or body.field or "preset",
        url=body.url,
        kind=body.kind,
        selector=body.selector,
        field=body.field,
        sample=body.sample or {},
    )
    db.add(preset)
    db.commit()
    db.refresh(preset)
    return {"id": preset.id}


@router.delete("/{project_id}/selector-presets/{preset_id}", summary="删除选择器预设")
def delete_selector_preset(
    project_id: str,
    preset_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    preset = db.get(SelectorPreset, preset_id)
    if preset is None or preset.project_id != project.id or preset.tenant_id != user.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "预设不存在")
    db.delete(preset)
    db.commit()
    return {"deleted": preset_id}


# --------------------------------------------------------------------------- #
# 统计
# --------------------------------------------------------------------------- #
@router.get("/{project_id}/stats", summary="项目统计")
def project_stats(project_id: str, user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    project = get_project(db, user.tenant_id, project_id)
    records_total = int(
        db.execute(
            select(func.count(Record.id)).where(
                Record.project_id == project.id,
                Record.tenant_id == user.tenant_id,
                Record.is_current.is_(True),
                Record.is_deleted.is_(False),
            )
        ).scalar()
        or 0
    )
    runs_total = int(
        db.execute(
            select(func.count(Run.id)).where(
                Run.project_id == project.id, Run.tenant_id == user.tenant_id
            )
        ).scalar()
        or 0
    )
    last_run = db.execute(
        select(Run)
        .where(Run.project_id == project.id, Run.tenant_id == user.tenant_id)
        .order_by(Run.created_at.desc())
        .limit(1)
    ).scalars().first()
    by_change = db.execute(
        select(Record.change_type, func.count(Record.id))
        .where(
            Record.project_id == project.id,
            Record.tenant_id == user.tenant_id,
            Record.is_current.is_(True),
            Record.is_deleted.is_(False),
        )
        .group_by(Record.change_type)
    ).all()
    return {
        "projectId": project.id,
        "records": records_total,
        "runs": runs_total,
        "byChangeType": {change: count for change, count in by_change},
        "lastRun": {
            "id": last_run.id,
            "status": last_run.status,
            "createdAt": last_run.created_at,
            "stats": last_run.stats or {},
        }
        if last_run
        else None,
        "updatedAt": project.updated_at,
        "limits": _limits_of(project.config or {}),
    }
