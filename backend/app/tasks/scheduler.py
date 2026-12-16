"""Cron 定时调度：计算下次执行、触发任务、失败告警。"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any

from croniter import croniter
from sqlalchemy import select

from ..config import settings
from ..db import SessionLocal, init_db
from ..models import Project, Run, Schedule
from . import queue as task_queue
from .queue import enqueue

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

FALLBACK_OFFSETS = {"Asia/Shanghai": 8, "Asia/Hong_Kong": 8, "Asia/Tokyo": 9, "UTC": 0, "Europe/London": 0}


def _zone(tz: str):
    if ZoneInfo is not None:
        try:
            return ZoneInfo(tz)
        except Exception:
            pass
    offset = FALLBACK_OFFSETS.get(tz, 8)
    return timezone(timedelta(hours=offset))


def compute_next(cron: str, tz: str, base: datetime | None = None) -> datetime:
    """返回下次执行时间（UTC naive，入库用）。"""
    base_utc = base or datetime.now(timezone.utc)
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=timezone.utc)
    local = base_utc.astimezone(_zone(tz))
    nxt = croniter(cron, local).get_next(datetime)
    return nxt.astimezone(timezone.utc).replace(tzinfo=None)


def validate_cron(cron: str) -> bool:
    try:
        return bool(croniter.is_valid(cron))
    except Exception:
        return False


def create_run_for_schedule(db, schedule: Schedule, *, trigger: str = "schedule") -> Run:
    project = db.get(Project, schedule.project_id)
    run = Run(
        tenant_id=schedule.tenant_id,
        project_id=schedule.project_id,
        workflow_id=project.workflow_id if project else None,
        status="queued",
        trigger=trigger,
        priority=schedule.priority,
        params=schedule.params or {},
        created_by=schedule.created_by,
        graph_snapshot={},
    )
    db.add(run)
    db.flush()
    task = enqueue(
        db,
        tenant_id=schedule.tenant_id,
        project_id=schedule.project_id,
        kind="run",
        payload={"schedule_id": schedule.id, "params": schedule.params or {}},
        priority=schedule.priority,
        run_id=run.id,
        max_attempts=3,
        created_by=schedule.created_by,
    )
    run.task_id = task.id
    db.commit()
    return run


def reap_stale_runs(db, minutes: int = 15) -> int:
    """回收 Worker 失联后残留的 running 运行。"""
    threshold = datetime.utcnow() - timedelta(minutes=minutes)
    rows = db.execute(
        select(Run).where(
            Run.status == "running",
            (Run.heartbeat_at.is_(None)) | (Run.heartbeat_at < threshold),
        )
    ).scalars().all()
    for run in rows:
        run.status = "failed"
        run.error = "Worker 失联，任务已被调度器回收（可重跑或续跑）"
        run.finished_at = datetime.utcnow()
        from ..models import Project
        from ..services.run_inbox import publish_run_status
        publish_run_status(db, run, db.get(Project, run.project_id), 'failed')
    if rows:
        db.commit()
    return len(rows)


def tick(db, *, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.utcnow()
    triggered: list[dict[str, Any]] = []
    reap_stale_runs(db)
    schedules = db.execute(select(Schedule).where(Schedule.enabled.is_(True))).scalars().all()
    for sch in schedules:
        if sch.next_run_at and sch.next_run_at > now:
            continue
        if sch.max_runs and sch.run_count >= sch.max_runs:
            sch.enabled = False
            sch.next_run_at = None
            db.commit()
            continue
        if not validate_cron(sch.cron):
            sch.last_status = "invalid_cron"
            db.commit()
            continue
        try:
            run = create_run_for_schedule(db, sch)
            sch.run_count += 1
            sch.last_run_at = now
            sch.last_status = "triggered"
            sch.last_run_id = run.id
            sch.next_run_at = compute_next(sch.cron, sch.timezone, now)
            db.commit()
            triggered.append({"schedule_id": sch.id, "run_id": run.id, "name": sch.name})
        except Exception as exc:
            sch.last_status = f"error: {str(exc)[:120]}"
            db.commit()
    return triggered


def loop_forever() -> None:
    init_db()
    print(f"[scheduler] 启动，tick={settings.scheduler_tick}s", flush=True)
    while True:
        db = SessionLocal()
        try:
            fired = tick(db)
            for item in fired:
                print(f"[scheduler] 触发 {item['name']} → run {item['run_id']}", flush=True)
        except Exception as exc:
            print(f"[scheduler] 异常: {exc}", flush=True)
        finally:
            db.close()
        time.sleep(settings.scheduler_tick)


if __name__ == "__main__":
    loop_forever()
