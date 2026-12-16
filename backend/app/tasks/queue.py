"""基于数据库的任务队列（SQLite / MySQL / PostgreSQL）：优先级、公平调度、租约、重试、取消、断点恢复。"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from ..config import settings
from ..db import session_scope
from ..models import Project, Run, RunEvent, Task
from .retry import classify_exception, decide


def _now() -> datetime:
    return datetime.utcnow()


def enqueue(
    db: Session,
    *,
    tenant_id: str,
    project_id: str,
    kind: str = "run",
    payload: dict[str, Any] | None = None,
    priority: int = 5,
    run_id: str | None = None,
    max_attempts: int | None = None,
    delay: float = 0,
    created_by: str | None = None,
) -> Task:
    task = Task(
        tenant_id=tenant_id,
        project_id=project_id,
        run_id=run_id,
        kind=kind,
        status="queued" if delay <= 0 else "pending",
        priority=max(1, min(9, int(priority))),
        payload=payload or {},
        max_attempts=max_attempts or settings.max_attempts_default,
        next_run_at=_now() + timedelta(seconds=max(0, delay)),
        created_by=created_by,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def positions(db: Session, tenant_id: str) -> dict[str, int]:
    rows = db.execute(
        select(Task.status, func.count(Task.id))
        .where(Task.tenant_id == tenant_id, Task.status.in_(["pending", "queued", "retrying", "running"]))
        .group_by(Task.status)
    ).all()
    return {status: count for status, count in rows}


def claim_next(db: Session, *, worker_id: str, limit: int = 200) -> Task | None:
    """抢占一个任务：优先级 + 租户公平（running 最少的租户优先）。"""
    now = _now()
    stale = (
        select(Task.id)
        .where(
            Task.status == "running",
            Task.lease_until.is_not(None),
            Task.lease_until < now,
        )
        .limit(50)
    )
    stale_ids = [r[0] for r in db.execute(stale).all()]
    if stale_ids:
        db.execute(
            update(Task)
            .where(Task.id.in_(stale_ids))
            .values(status="retrying", worker_id=None, lease_until=None, next_run_at=now)
        )
        db.commit()

    candidates = db.execute(
        select(Task)
        .where(
            Task.status.in_(["pending", "queued", "retrying"]),
            Task.next_run_at <= now,
            (Task.lease_until.is_(None)) | (Task.lease_until < now),
        )
        .order_by(Task.priority.asc(), Task.next_run_at.asc())
        .limit(limit)
    ).scalars().all()
    if not candidates:
        return None

    # 各租户当前 running 数（公平调度）
    running_counts = dict(
        db.execute(
            select(Task.tenant_id, func.count(Task.id))
            .where(Task.status == "running")
            .group_by(Task.tenant_id)
        ).all()
    )
    candidates.sort(
        key=lambda t: (running_counts.get(t.tenant_id, 0), t.priority, t.next_run_at)
    )

    for task in candidates:
        res = db.execute(
            update(Task)
            .where(
                Task.id == task.id,
                Task.status.in_(["pending", "queued", "retrying"]),
                (Task.lease_until.is_(None)) | (Task.lease_until < now),
            )
            .values(
                status="running",
                worker_id=worker_id,
                attempts=Task.attempts + 1,
                lease_until=now + timedelta(seconds=settings.lease_seconds),
            )
        )
        db.commit()
        if res.rowcount == 1:
            db.refresh(task)
            if task.run_id:
                db.execute(
                    update(Run)
                    .where(Run.id == task.run_id)
                    .values(status="running", started_at=func.coalesce(Run.started_at, now), worker_id=worker_id, heartbeat_at=now)
                )
                db.commit()
            return task
    return None


def heartbeat(db: Session, task_id: str, *, extra: int = 0, worker_id: str | None = None) -> None:
    now = _now()
    conditions = [Task.id == task_id, Task.status == "running"]
    if worker_id is not None:
        conditions.append(Task.worker_id == worker_id)
    db.execute(
        update(Task)
        .where(*conditions)
        .values(lease_until=now + timedelta(seconds=settings.lease_seconds + extra))
    )
    db.commit()


def finish(db: Session, task: Task, *, status: str, message: str = "") -> None:
    task.status = status
    task.lease_until = None
    task.last_error = message[:4000] if message else task.last_error
    db.commit()


def fail(
    db: Session,
    task: Task,
    exc: BaseException | None,
    *,
    status_code: int | None = None,
    message: str = "",
) -> dict[str, Any]:
    decision = decide(exc, status=status_code, attempts=task.attempts, max_attempts=task.max_attempts)
    detail = {
        "retry": decision.retry,
        "error_class": decision.error_class,
        "delay": decision.delay,
        "reason": decision.reason,
    }
    if decision.retry:
        task.status = "retrying"
        task.worker_id = None
        task.lease_until = None
        task.next_run_at = _now() + timedelta(seconds=decision.delay)
        task.error_class = decision.error_class
        task.last_error = (message or str(exc) or decision.reason)[:4000]
        if task.run_id:
            run = db.get(Run, task.run_id)
            if run and not run.cancel_requested:
                run.status = "retrying"
                run.error = task.last_error
                run.finished_at = None
        db.commit()
        if task.run_id:
            db.add(
                RunEvent(
                    run_id=task.run_id,
                    tenant_id=task.tenant_id,
                    level="retry",
                    message=f"第 {task.attempts} 次失败（{decision.error_class}），{round(decision.delay)}s 后重试：{decision.reason}",
                )
            )
            db.commit()
    else:
        task.status = "failed"
        task.lease_until = None
        task.error_class = decision.error_class
        task.last_error = (message or str(exc) or decision.reason)[:4000]
        db.commit()
        if task.run_id:
            run = db.get(Run, task.run_id)
            if run and run.status not in ("canceled", "completed", "partial"):
                run.status = "failed"
                run.error = task.last_error
                run.finished_at = _now()
                from ..models import Project
                from ..services.run_inbox import publish_run_status
                publish_run_status(db, run, db.get(Project, run.project_id), 'failed')
                db.commit()
    return detail


def cancel(db: Session, tenant_id: str, *, task_id: str | None = None, run_id: str | None = None) -> int:
    now = _now()
    cond = [Task.tenant_id == tenant_id]
    if task_id:
        cond.append(Task.id == task_id)
    if run_id:
        cond.append(Task.run_id == run_id)
    tasks = db.execute(
        select(Task).where(*cond, Task.status.in_(["pending", "queued", "retrying", "running"]))
    ).scalars().all()
    for t in tasks:
        t.status = "canceled"
        t.lease_until = None
        if t.run_id:
            run = db.get(Run, t.run_id)
            if run and run.status not in ("completed", "partial"):
                run.cancel_requested = True
                if run.status in ("pending", "queued", "retrying"):
                    run.status = "canceled"
                    run.finished_at = now
    db.commit()
    return len(tasks)


def recover_orphans(db: Session, *, stale_seconds: int | None = None) -> int:
    """服务重启：把过期租约/僵死运行的任务放回队列（断点续爬由 Run.checkpoint 支撑）。"""
    stale_seconds = stale_seconds or settings.lease_seconds * 2
    threshold = _now() - timedelta(seconds=stale_seconds)
    rows = db.execute(
        select(Task).where(
            Task.status == "running",
            (Task.lease_until.is_(None)) | (Task.lease_until < _now()),
        )
    ).scalars().all()
    for t in rows:
        t.status = "retrying"
        t.worker_id = None
        t.lease_until = None
        t.next_run_at = _now()
    db.commit()
    return len(rows)


def reconcile_finished_tasks(db: Session) -> int:
    """把所属运行已终结、任务却仍在 running/queued/retrying 的僵尸任务关闭。"""
    rows = db.execute(
        select(Task).where(Task.status.in_(["running", "queued", "retrying", "pending"]))
    ).scalars().all()
    fixed = 0
    for task in rows:
        if not task.run_id:
            continue
        run = db.get(Run, task.run_id)
        if run is None or run.status not in ("completed", "partial", "failed", "canceled"):
            continue
        task.status = run.status if run.status in ("failed", "canceled") else "completed"
        task.lease_until = None
        task.worker_id = None
        task.last_error = task.last_error or "运行已结束，任务自动关闭"
        fixed += 1
    if fixed:
        db.commit()
    return fixed


def queue_stats(db: Session, tenant_id: str | None = None) -> dict[str, Any]:
    q = select(Task.status, func.count(Task.id))
    if tenant_id:
        q = q.where(Task.tenant_id == tenant_id)
    q = q.group_by(Task.status)
    counts = {s: c for s, c in db.execute(q).all()}
    total = sum(counts.values())
    return {"counts": counts, "total": total}
