"""单次任务执行入口：装配上下文、运行图、收敛状态、通知。"""
from __future__ import annotations

import traceback
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import Project, Run, RunEvent, Task, Tenant, Workflow
from ..services.run_inbox import publish_run_status
from .context import RunCanceled, RunContext
from .runtime import Runtime
from .workflow import run_graph


def _final_status(ctx: RunContext, summary: dict[str, Any]) -> str:
    produced = summary.get("created", 0) + summary.get("updated", 0) + summary.get("unchanged", 0)
    errors = summary.get("errors", 0)
    if errors and produced:
        return "partial"
    if errors and not produced:
        return "failed"
    return "completed"


def execute_run(run_id: str, *, worker_id: str = "inline", task: Task | None = None) -> dict[str, Any]:
    db: Session = SessionLocal()
    rt: Runtime | None = None
    try:
        # Task 必须由执行会话管理，不能提交 Worker 会话中的 ORM 对象。
        task = db.get(Task, task.id) if task is not None else None
        run = db.get(Run, run_id)
        if run is None:
            if task is not None:
                task.status = "failed"
                task.last_error = "run 不存在"
                task.lease_until = None
                db.commit()
            return {"ok": False, "error": "run 不存在"}
        if run.status in ("completed", "partial", "canceled", "failed"):
            # 运行已终结：同步关闭队列任务，避免租约过期后被反复重跑
            if task is not None and task.status != "canceled":
                task.status = run.status if run.status in ("failed", "canceled") else "completed"
                task.lease_until = None
                db.commit()
            return {"ok": True, "skipped": True, "status": run.status}
        project = db.get(Project, run.project_id)
        if project is None:
            run.status = "failed"
            run.error = "项目不存在"
            run.finished_at = datetime.utcnow()
            if task is not None:
                task.status = "failed"
                task.lease_until = None
            publish_run_status(db, run, None, 'failed')
            db.commit()
            return {"ok": False, "error": "项目不存在"}
        tenant = db.get(Tenant, run.tenant_id)

        graph = run.graph_snapshot or {}
        if not graph.get("nodes"):
            wf = db.get(Workflow, project.workflow_id) if project.workflow_id else None
            if wf:
                graph = wf.graph or {}
                run.graph_snapshot = graph
                run.workflow_id = wf.id
                run.workflow_version = wf.version
        if not graph.get("nodes"):
            run.status = "failed"
            run.error = "工作流为空"
            run.finished_at = datetime.utcnow()
            if task is not None:
                task.status = "failed"
                task.lease_until = None
            publish_run_status(db, run, project, 'failed')
            db.commit()
            return {"ok": False, "error": "工作流为空"}

        run.status = "running"
        run.error = ""
        run.worker_id = worker_id
        local_started = datetime.utcnow()
        run.started_at = run.started_at or local_started
        run.heartbeat_at = datetime.utcnow()
        publish_run_status(db, run, project, 'running')
        db.commit()

        ctx = RunContext(db, run, project, tenant, params=run.params)
        rt = Runtime(ctx)
        ctx.emit(f"开始执行工作流 v{run.workflow_version}", data={"nodes": len(graph.get("nodes", []))})

        try:
            summary = run_graph(rt, graph)
            status = _final_status(ctx, summary)
        except RunCanceled:
            ctx.save_checkpoint(rt.snapshot())
            status = "canceled"
            summary = ctx.snapshot_stats()
            ctx.emit("任务已取消，已保存断点", level="warn")
            if task is not None:
                task.status = "canceled"
                task.lease_until = None
                db.commit()
        except Exception as exc:
            ctx.save_checkpoint(rt.snapshot())
            status = "failed"
            summary = ctx.snapshot_stats()
            run.error = f"{type(exc).__name__}: {exc}"
            ctx.emit(f"执行失败：{run.error}", level="error")
            db.add(
                RunEvent(
                    run_id=run.id,
                    tenant_id=run.tenant_id,
                    level="error",
                    message=traceback.format_exc()[-4000:],
                )
            )
            db.commit()

            if task is not None:
                from ..tasks.queue import fail

                decision = fail(db, task, exc)
                if decision["retry"]:
                    run.status = "retrying"
                    run.stats = summary
                    run.finished_at = None
                    db.commit()
                    return {"ok": False, "status": "retrying", "stats": summary}

        # 节点级失败（返回 error 状态而不是抛异常）时，run.error 也要有内容，
        # 否则前端只能看到一个空的失败原因
        if status == "failed" and not run.error:
            first_err = next(
                (e for e in (ctx.logs or []) if str(e.get("level")) == "error"),
                None,
            )
            if first_err:
                run.error = str(first_err.get("message") or "")[:500]
            else:
                failed = [n for n in (summary.get("nodeReports") or []) if n.get("status") == "error"]
                if failed:
                    run.error = f"{failed[0].get('type') or failed[0].get('nodeId')} 节点失败：{failed[0].get('message') or ''}"[:500]

        run.status = status
        run.stats = summary
        run.finished_at = datetime.utcnow()
        run.duration_ms = int((datetime.utcnow() - local_started).total_seconds() * 1000)
        run.checkpoint = ctx.checkpoint
        run.logs = {"events": ctx.logs[-200:], "nodes": summary.get("nodeReports", [])}

        publish_run_status(db, run, project, status)

        db.commit()

        if task is not None and task.status not in ("canceled",):
            task.status = "completed" if status in ("completed", "partial") else "failed"
            task.lease_until = None
            db.commit()

        try:
            from ..services.notifier import notify_event

            notify_event(
                db,
                tenant_id=run.tenant_id,
                project=project,
                event=f"run.{status}",
                run_id=run.id,
                status=status,
                stats=summary,
                error=run.error,
            )
        except Exception:
            pass

        return {"ok": status != "failed", "status": status, "stats": summary}
    finally:
        try:
            if rt is not None:
                rt.close()
        finally:
            db.close()
