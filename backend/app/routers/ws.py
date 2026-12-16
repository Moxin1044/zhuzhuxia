"""WebSocket 路由：运行事件实时推送、队列状态、接管等待。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import func, select

from ..db import SessionLocal
from ..models import Project, Run, RunEvent, Task, TakeoverSession, User, utcnow
from ..security import decode_token, role_at_least
from ..tasks.queue import cancel as cancel_tasks


router = APIRouter(prefix="/ws", tags=["ws"])

POLL_SECONDS = 1.0
HEARTBEAT_SECONDS = 15.0


# --------------------------------------------------------------------------- #
# 鉴权
# --------------------------------------------------------------------------- #
def ws_principal(token: str) -> dict[str, Any] | None:
    claims = decode_token(token or "")
    if not claims or claims.get("typ") != "access":
        return None
    db = SessionLocal()
    try:
        user = db.get(User, claims.get("sub") or "")
        if user is None or not user.is_active or user.tenant_id != claims.get("tid"):
            return None
        return {"user_id": user.id, "tenant_id": user.tenant_id, "role": user.role}
    finally:
        db.close()


def _project_ids(principal: dict[str, Any]):
    query = select(Project.id).where(
        Project.tenant_id == principal["tenant_id"],
        Project.deleted_at.is_(None),
    )
    if not role_at_least(principal["role"], "admin"):
        query = query.where(Project.created_by == principal["user_id"])
    return query


def _visible_run(db, principal: dict[str, Any], run_id: str) -> Run | None:
    return db.scalar(select(Run).where(
        Run.id == run_id,
        Run.tenant_id == principal["tenant_id"],
        Run.project_id.in_(_project_ids(principal)),
    ))


def _queue_positions(db, principal: dict[str, Any]) -> dict[str, int]:
    rows = db.execute(select(Task.status, func.count(Task.id)).where(
        Task.tenant_id == principal["tenant_id"],
        Task.project_id.in_(_project_ids(principal)),
        Task.status.in_(["pending", "queued", "retrying", "running"]),
    ).group_by(Task.status)).all()
    return dict(rows)


async def _reject(ws: WebSocket, reason: str) -> None:
    await ws.accept()
    await ws.send_json({"type": "error", "message": reason})
    await ws.close(code=4401)


# --------------------------------------------------------------------------- #
# 运行事件流
# --------------------------------------------------------------------------- #
@router.websocket("/runs/{run_id}")
async def run_stream(
    ws: WebSocket,
    run_id: str,
    token: str = Query(default=""),
    since: int = Query(default=0, ge=0),
) -> None:
    principal = ws_principal(token)
    if principal is None:
        await _reject(ws, "凭证无效")
        return

    db = SessionLocal()
    try:
        run = _visible_run(db, principal, run_id)
        if run is None:
            await _reject(ws, "运行不存在")
            return
    finally:
        db.close()

    await ws.accept()
    last_id = since
    await ws.send_json(
        {
            "type": "ready",
            "runId": run_id,
            "lastId": last_id,
            "serverTime": datetime.utcnow().isoformat(timespec="seconds"),
        }
    )

    loop = asyncio.get_running_loop()
    last_beat = loop.time()
    try:
        while True:
            db = SessionLocal()
            try:
                run = _visible_run(db, principal, run_id)
                if run is None:
                    await ws.send_json({"type": "gone", "runId": run_id})
                    break
                events = db.execute(
                    select(RunEvent)
                    .where(RunEvent.run_id == run_id, RunEvent.tenant_id == principal["tenant_id"], RunEvent.id > last_id)
                    .order_by(RunEvent.id.asc())
                    .limit(200)
                ).scalars().all()
                payload = [
                    {
                        "id": e.id,
                        "level": e.level,
                        "nodeId": e.node_id,
                        "message": e.message,
                        "data": e.data or {},
                        "createdAt": e.created_at.isoformat(timespec="seconds")
                        if isinstance(e.created_at, datetime)
                        else str(e.created_at),
                    }
                    for e in events
                ]
                if payload:
                    last_id = payload[-1]["id"]
                    await ws.send_json({"type": "events", "runId": run_id, "items": payload})
                if run.status in ("completed", "partial", "failed", "canceled"):
                    # 满批次时继续排空事件，避免已结束运行丢失第 201 条及后续日志。
                    if len(events) == 200:
                        continue
                    await ws.send_json(
                        {
                            "type": "finished",
                            "runId": run_id,
                            "status": run.status,
                            "stats": run.stats or {},
                            "nodeStatus": (run.checkpoint or {}).get("node_status", {}),
                            "error": run.error,
                        }
                    )
                    break
                if loop.time() - last_beat >= HEARTBEAT_SECONDS:
                    await ws.send_json(
                        {
                            "type": "heartbeat",
                            "runId": run_id,
                            "status": run.status,
                            "stats": run.stats or {},
                            "nodeStatus": (run.checkpoint or {}).get("node_status", {}),
                            "lastId": last_id,
                            "serverTime": datetime.utcnow().isoformat(timespec="seconds"),
                        }
                    )
                    last_beat = loop.time()
            finally:
                db.close()

            try:
                message = await asyncio.wait_for(ws.receive_json(), timeout=POLL_SECONDS)
            except asyncio.TimeoutError:
                continue
            except (WebSocketDisconnect, RuntimeError):
                return

            action = str((message or {}).get("action", "")).strip()
            if action == "cancel":
                if not role_at_least(principal["role"], "operator"):
                    await ws.send_json({"type": "error", "message": "权限不足"})
                    continue
                db = SessionLocal()
                try:
                    run = _visible_run(db, principal, run_id)
                    if run is not None and run.status not in ("completed", "partial", "failed", "canceled"):
                        run.cancel_requested = True
                        if run.status == "queued":
                            run.status = "canceled"
                            run.finished_at = utcnow()
                        db.commit()
                        cancel_tasks(db, principal["tenant_id"], run_id=run_id)
                        await ws.send_json({"type": "canceled", "runId": run_id})
                finally:
                    db.close()
            elif action == "ping":
                await ws.send_json({"type": "pong", "ts": datetime.utcnow().isoformat(timespec="seconds")})
    except WebSocketDisconnect:
        return


# --------------------------------------------------------------------------- #
# 队列状态
# --------------------------------------------------------------------------- #
@router.websocket("/queue")
async def queue_stream(ws: WebSocket, token: str = Query(default="")) -> None:
    principal = ws_principal(token)
    if principal is None:
        await _reject(ws, "凭证无效")
        return

    await ws.accept()
    try:
        while True:
            db = SessionLocal()
            try:
                stats = {
                    "positions": _queue_positions(db, principal),
                    "serverTime": datetime.utcnow().isoformat(timespec="seconds"),
                }
            finally:
                db.close()
            await ws.send_json({"type": "queue", "data": stats})
            try:
                await asyncio.wait_for(ws.receive_json(), timeout=5.0)
            except asyncio.TimeoutError:
                continue
            except (WebSocketDisconnect, RuntimeError):
                return
    except WebSocketDisconnect:
        return


# --------------------------------------------------------------------------- #
# 接管等待
# --------------------------------------------------------------------------- #
@router.websocket("/takeovers/{takeover_id}")
async def takeover_stream(
    ws: WebSocket,
    takeover_id: str,
    token: str = Query(default=""),
) -> None:
    principal = ws_principal(token)
    if principal is None:
        await _reject(ws, "凭证无效")
        return

    db = SessionLocal()
    try:
        session = db.get(TakeoverSession, takeover_id)
        if session is None or session.tenant_id != principal["tenant_id"] or _visible_run(db, principal, session.run_id) is None:
            await _reject(ws, "接管会话不存在")
            return
    finally:
        db.close()

    await ws.accept()
    try:
        while True:
            db = SessionLocal()
            try:
                session = db.get(TakeoverSession, takeover_id)
                if session is None or session.tenant_id != principal["tenant_id"] or _visible_run(db, principal, session.run_id) is None:
                    await ws.send_json({"type": "gone", "takeoverId": takeover_id})
                    break
                await ws.send_json(
                    {
                        "type": "takeover",
                        "takeoverId": session.id,
                        "status": session.status,
                        "claimedBy": session.claimed_by,
                        "result": session.result or {},
                        "url": session.url,
                        "reason": session.reason,
                        "expiresAt": session.expires_at.isoformat(timespec="seconds")
                        if session.expires_at
                        else "",
                    }
                )
                if session.status in ("done", "canceled"):
                    break
            finally:
                db.close()
            try:
                message = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
            except asyncio.TimeoutError:
                continue
            except (WebSocketDisconnect, RuntimeError):
                return
            if str((message or {}).get("action", "")).strip() == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        return


# --------------------------------------------------------------------------- #
# 蛛网监控：全局运行 / 队列 / Worker
# --------------------------------------------------------------------------- #
@router.websocket("/monitor")
async def monitor_stream(ws: WebSocket, token: str = Query(default="")) -> None:
    principal = ws_principal(token)
    if principal is None:
        await _reject(ws, "凭证无效")
        return
    await ws.accept()
    tenant_id = principal["tenant_id"]
    # 管理员看全租户；其他人只看自己项目的运行，避免速览里出现别人的任务
    from ..security import ROLE_LEVEL

    is_admin = ROLE_LEVEL.get(principal["role"], 0) >= ROLE_LEVEL.get("admin", 60)
    try:
        while True:
            db = SessionLocal()
            try:
                from ..models import WorkerNode

                run_q = select(Run).where(Run.tenant_id == tenant_id)
                if not is_admin:
                    run_q = run_q.where(Run.project_id.in_(_project_ids(principal)))
                runs = db.execute(run_q.order_by(Run.created_at.desc()).limit(20)).scalars().all()
                task_q = select(Task).where(Task.tenant_id == tenant_id)
                if not is_admin:
                    task_q = task_q.where(Task.project_id.in_(_project_ids(principal)))
                tasks = db.execute(task_q.limit(500)).scalars().all()
                queue: dict[str, int] = {}
                for t in tasks:
                    queue[t.status] = queue.get(t.status, 0) + 1
                workers = db.execute(
                    select(WorkerNode)
                    .where(WorkerNode.last_heartbeat >= datetime.utcnow() - timedelta(minutes=10))
                    .order_by(WorkerNode.last_heartbeat.desc())
                    .limit(10)
                ).scalars().all()
                now = datetime.utcnow()
                await ws.send_json(
                    {
                        "type": "monitor",
                        "ts": now.isoformat(),
                        "runs": [
                            {
                                "id": r.id,
                                "project_id": r.project_id,
                                "status": r.status,
                                "trigger": r.trigger,
                                "priority": r.priority,
                                "stats": r.stats or {},
                                "nodes": (r.checkpoint or {}).get("node_status", {}),
                                "pages": (r.checkpoint or {}).get("pages", 0),
                                "created_at": r.created_at.isoformat(),
                                "duration_ms": r.duration_ms or 0,
                                "error": r.error,
                            }
                            for r in runs
                        ],
                        "queue": queue,
                        "workers": [
                            {
                                "id": w.id,
                                "name": w.name,
                                "status": "online"
                                if w.last_heartbeat and (now - w.last_heartbeat).total_seconds() < 60
                                else "offline",
                                "running": w.running,
                                "concurrency": w.concurrency,
                                "load": w.load or {},
                            }
                            for w in workers
                        ],
                    }
                )
            finally:
                db.close()
            try:
                await asyncio.wait_for(ws.receive_json(), timeout=1.5)
            except asyncio.TimeoutError:
                continue
            except (WebSocketDisconnect, RuntimeError):
                return
    except WebSocketDisconnect:
        return
