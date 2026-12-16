"""定时路由：Cron 计划 CRUD、启停、立即触发、下次执行时间预览。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Project, Run, Schedule, utcnow
from ..services.audit import write_audit
from .runs import _create_run
from .system import CurrentUserDep, client_meta


router = APIRouter(prefix="/schedules", tags=["schedules"])

MISFIRE = ("skip", "run_once")


# --------------------------------------------------------------------------- #
# 载荷
# --------------------------------------------------------------------------- #
class ScheduleIn(BaseModel):
    project_id: str = Field(min_length=1, max_length=32)
    name: str = ""
    cron: str = Field(default="0 3 * * *", max_length=64)
    timezone: str = "Asia/Shanghai"
    enabled: bool = True
    params: dict[str, Any] = Field(default_factory=dict)
    priority: int = Field(default=5, ge=1, le=9)
    max_runs: int = Field(default=0, ge=0, le=1000000)
    misfire: str = "skip"


class SchedulePatch(BaseModel):
    name: str | None = None
    cron: str | None = Field(default=None, max_length=64)
    timezone: str | None = None
    enabled: bool | None = None
    params: dict[str, Any] | None = None
    priority: int | None = Field(default=None, ge=1, le=9)
    max_runs: int | None = Field(default=None, ge=0, le=1000000)
    misfire: str | None = None


class CronPreviewIn(BaseModel):
    cron: str = Field(max_length=64)
    timezone: str = "Asia/Shanghai"
    count: int = Field(default=5, ge=1, le=20)


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
def _tz(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except Exception:
        # Windows 无 tzdata 时的兜底：固定偏移时区
        fixed = {
            "Asia/Shanghai": timezone(timedelta(hours=8)),
            "Asia/Tokyo": timezone(timedelta(hours=9)),
            "UTC": timezone.utc,
            "Etc/UTC": timezone.utc,
        }
        return fixed.get(name, timezone.utc)


def validate_cron(expr: str) -> str:
    text = (expr or "").strip()
    if not text or not croniter.is_valid(text):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Cron 表达式非法: {expr!r}")
    return text


def compute_next(cron: str, tz_name: str = "Asia/Shanghai", base: datetime | None = None) -> datetime:
    tz = _tz(tz_name)
    anchor = (base or utcnow()).replace(tzinfo=timezone.utc).astimezone(tz)
    nxt = croniter(cron, anchor).get_next(datetime)
    return nxt.astimezone(timezone.utc).replace(tzinfo=None)


def schedule_out(s: Schedule) -> dict[str, Any]:
    return {
        "id": s.id,
        "projectId": s.project_id,
        "name": s.name,
        "cron": s.cron,
        "timezone": s.timezone,
        "enabled": s.enabled,
        "params": s.params or {},
        "priority": s.priority,
        "maxRuns": s.max_runs,
        "runCount": s.run_count,
        "nextRunAt": s.next_run_at,
        "lastRunAt": s.last_run_at,
        "lastStatus": s.last_status,
        "lastRunId": s.last_run_id,
        "misfire": s.misfire,
        "createdAt": s.created_at,
    }


def get_schedule(db: Session, tenant_id: str, schedule_id: str) -> Schedule:
    row = db.get(Schedule, schedule_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "定时计划不存在")
    return row


def _project(db: Session, tenant_id: str, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.tenant_id != tenant_id or project.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "项目不存在")
    return project


# --------------------------------------------------------------------------- #
# 预览
# --------------------------------------------------------------------------- #
@router.post("/preview", summary="预览 Cron 下次执行时间")
def preview_cron(body: CronPreviewIn, user: CurrentUserDep) -> dict[str, Any]:
    cron = validate_cron(body.cron)
    tz = _tz(body.timezone)
    local_anchor = utcnow().replace(tzinfo=timezone.utc).astimezone(tz)
    times: list[str] = []
    cursor = local_anchor
    for _ in range(body.count):
        cursor = croniter(cron, cursor).get_next(datetime)
        times.append(cursor.isoformat(timespec="minutes"))
    return {"cron": cron, "timezone": body.timezone, "next": times}


# --------------------------------------------------------------------------- #
# CRUD
# --------------------------------------------------------------------------- #
@router.get("", summary="定时计划列表")
def list_schedules(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    project_id: str | None = Query(default=None),
    enabled: bool | None = Query(default=None),
) -> dict[str, Any]:
    cond = [Schedule.tenant_id == user.tenant_id]
    if project_id:
        cond.append(Schedule.project_id == project_id)
    if enabled is not None:
        cond.append(Schedule.enabled.is_(enabled))
    rows = db.execute(select(Schedule).where(*cond).order_by(Schedule.next_run_at.asc())).scalars().all()
    return {"items": [schedule_out(s) for s in rows]}


@router.post("", status_code=status.HTTP_201_CREATED, summary="创建定时计划")
def create_schedule(
    body: ScheduleIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = _project(db, user.tenant_id, body.project_id)
    cron = validate_cron(body.cron)
    if body.misfire not in MISFIRE:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "misfire 仅支持 skip / run_once")
    schedule = Schedule(
        tenant_id=user.tenant_id,
        project_id=project.id,
        name=body.name or f"{project.name} 定时",
        cron=cron,
        timezone=body.timezone,
        enabled=body.enabled,
        params=body.params or {},
        priority=body.priority,
        max_runs=body.max_runs,
        misfire=body.misfire,
        next_run_at=compute_next(cron, body.timezone) if body.enabled else None,
        created_by=user.user_id,
    )
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="schedule.create",
        resource_type="schedule",
        resource_id=schedule.id,
        detail={"cron": cron, "project": project.id},
        **client_meta(request),
    )
    return schedule_out(schedule)


@router.get("/{schedule_id}", summary="定时计划详情")
def read_schedule(schedule_id: str, user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    schedule = get_schedule(db, user.tenant_id, schedule_id)
    data = schedule_out(schedule)
    project = db.get(Project, schedule.project_id)
    data["projectName"] = project.name if project else ""
    return data


@router.patch("/{schedule_id}", summary="更新定时计划")
def patch_schedule(
    schedule_id: str,
    body: SchedulePatch,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    schedule = get_schedule(db, user.tenant_id, schedule_id)
    changes = body.model_dump(exclude_none=True)
    if "cron" in changes:
        changes["cron"] = validate_cron(changes["cron"])
    if "misfire" in changes and changes["misfire"] not in MISFIRE:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "misfire 仅支持 skip / run_once")
    for field, value in changes.items():
        setattr(schedule, field, value)
    cron = changes.get("cron", schedule.cron)
    tz = changes.get("timezone", schedule.timezone)
    if schedule.enabled and ("cron" in changes or "timezone" in changes or "enabled" in changes):
        schedule.next_run_at = compute_next(cron, tz)
    if not schedule.enabled:
        schedule.next_run_at = None
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="schedule.update",
        resource_type="schedule",
        resource_id=schedule.id,
        detail=changes,
        **client_meta(request),
    )
    return schedule_out(schedule)


@router.delete("/{schedule_id}", summary="删除定时计划")
def delete_schedule(
    schedule_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    schedule = get_schedule(db, user.tenant_id, schedule_id)
    db.delete(schedule)
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="schedule.delete",
        resource_type="schedule",
        resource_id=schedule_id,
        **client_meta(request),
    )
    return {"deleted": schedule_id}


# --------------------------------------------------------------------------- #
# 启停 / 触发
# --------------------------------------------------------------------------- #
@router.post("/{schedule_id}/toggle", summary="启用 / 停用定时计划")
def toggle_schedule(
    schedule_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
    enabled: bool | None = Query(default=None),
) -> dict[str, Any]:
    schedule = get_schedule(db, user.tenant_id, schedule_id)
    target = (not schedule.enabled) if enabled is None else enabled
    schedule.enabled = target
    schedule.next_run_at = compute_next(schedule.cron, schedule.timezone) if target else None
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="schedule.toggle",
        resource_type="schedule",
        resource_id=schedule.id,
        detail={"enabled": target},
        **client_meta(request),
    )
    return schedule_out(schedule)


@router.post("/{schedule_id}/trigger", status_code=status.HTTP_201_CREATED, summary="立即执行一次")
def trigger_schedule(
    schedule_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    schedule = get_schedule(db, user.tenant_id, schedule_id)
    project = _project(db, user.tenant_id, schedule.project_id)
    if schedule.max_runs and schedule.run_count >= schedule.max_runs:
        raise HTTPException(status.HTTP_409_CONFLICT, "已达最大执行次数上限")
    run = _create_run(
        db,
        project=project,
        user_id=user.user_id,
        params=dict(schedule.params or {}),
        priority=schedule.priority,
        trigger="schedule",
    )
    schedule.run_count += 1
    schedule.last_run_at = utcnow()
    schedule.last_status = "queued"
    schedule.last_run_id = run.id
    if schedule.enabled:
        schedule.next_run_at = compute_next(schedule.cron, schedule.timezone)
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="schedule.trigger",
        resource_type="schedule",
        resource_id=schedule.id,
        detail={"runId": run.id},
        **client_meta(request),
    )
    return {"scheduleId": schedule.id, "runId": run.id, "status": run.status}


@router.get("/{schedule_id}/runs", summary="该计划的执行历史")
def schedule_runs(
    schedule_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    schedule = get_schedule(db, user.tenant_id, schedule_id)
    rows = db.execute(
        select(Run)
        .where(
            Run.tenant_id == user.tenant_id,
            Run.project_id == schedule.project_id,
            Run.trigger == "schedule",
        )
        .order_by(Run.created_at.desc())
        .limit(limit)
    ).scalars().all()
    total = int(
        db.execute(
            select(func.count(Run.id)).where(
                Run.tenant_id == user.tenant_id,
                Run.project_id == schedule.project_id,
                Run.trigger == "schedule",
            )
        ).scalar()
        or 0
    )
    return {
        "total": total,
        "items": [
            {
                "id": r.id,
                "status": r.status,
                "createdAt": r.created_at,
                "finishedAt": r.finished_at,
                "stats": r.stats or {},
            }
            for r in rows
        ],
    }
