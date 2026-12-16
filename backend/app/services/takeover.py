"""人工接管：验证码 / MFA 暂停任务，授权用户在受控会话中完成后恢复。"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any

from ..models import TakeoverSession
from .notifier import notify_event


def create_takeover(
    ctx,
    *,
    reason: str = "captcha",
    url: str = "",
    screenshot: str = "",
    timeout: int = 300,
) -> TakeoverSession:
    session = TakeoverSession(
        tenant_id=ctx.run.tenant_id,
        run_id=ctx.run.id,
        profile_id=(ctx.project.config or {}).get("login_profile_id"),
        url=url,
        reason=reason,
        screenshot=screenshot,
        status="waiting",
        expires_at=datetime.utcnow() + timedelta(seconds=timeout),
    )
    ctx.db.add(session)
    ctx.run.status = "paused"
    ctx.db.commit()
    ctx.emit(f"任务暂停，等待人工接管：{reason}", level="warn", data={"takeover_id": session.id})
    notify_event(
        ctx.db,
        tenant_id=ctx.run.tenant_id,
        project=ctx.project,
        event="takeover.required",
        text=f"项目「{ctx.project.name}」需要人工处理（{reason}），请前往任务详情接管。",
        run_id=ctx.run.id,
    )
    return session


def wait_for_takeover(
    ctx,
    *,
    reason: str = "captcha",
    url: str = "",
    timeout: int = 300,
    screenshot: str = "",
) -> dict[str, Any]:
    session = create_takeover(ctx, reason=reason, url=url, screenshot=screenshot, timeout=timeout)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ctx.db.expire_all()
        fresh = ctx.db.get(TakeoverSession, session.id)
        if fresh is None:
            break
        if fresh.status == "done":
            ctx.run.status = "running"
            ctx.db.commit()
            ctx.emit("人工接管完成，继续执行", data={"takeover_id": fresh.id})
            return {"resumed": True, "takeover_id": fresh.id, "result": fresh.result}
        if fresh.status == "canceled":
            ctx.run.status = "running"
            ctx.db.commit()
            return {"resumed": False, "takeover_id": fresh.id, "reason": "canceled"}
        ctx.check_cancel()
        time.sleep(2)
    fresh = ctx.db.get(TakeoverSession, session.id)
    if fresh is not None:
        fresh.status = "canceled"
    ctx.run.status = "running"
    ctx.db.commit()
    ctx.emit("人工接管超时", level="warn")
    return {"resumed": False, "takeover_id": session.id, "reason": "timeout"}
