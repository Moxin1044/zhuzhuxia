"""通知分发：飞书 Webhook（租户/项目配置、事件过滤、失败重试、历史记录）。"""
from __future__ import annotations

import json
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Notification, Project, Setting
from .feishu import build_run_card, send_text, send_webhook

DEFAULT_EVENTS = [
    "run.completed",
    "run.partial",
    "run.failed",
    "login.invalid",
    "takeover.required",
]

MAX_RETRIES = 2
RETRY_DELAYS = (1.0, 3.0)


# --------------------------------------------------------------------------- #
# 配置解析
# --------------------------------------------------------------------------- #
def resolve_config(db: Session, tenant_id: str, project: Project | None = None) -> dict[str, Any]:
    """项目配置优先，其次租户设置 notify.feishu。"""
    config: dict[str, Any] = {}
    setting = db.execute(
        select(Setting).where(Setting.tenant_id == tenant_id, Setting.key == "notify.feishu")
    ).scalars().first()
    if setting and isinstance(setting.value, dict):
        config.update(setting.value)
    # 项目所有者的个人机器人优先于租户级默认，任务通知才能发到本人
    if project is not None:
        from ..models import User

        owner = db.get(User, project.created_by) if project.created_by else None
        if owner is not None and (owner.feishu_webhook or "").strip():
            config["webhook"] = owner.feishu_webhook.strip()
            config["secret"] = (owner.feishu_secret or "").strip()
            config["enabled"] = True
    if project is not None:
        project_cfg = (project.config or {}).get("notify") or {}
        for key, value in project_cfg.items():
            if value not in (None, ""):
                config[key] = value
    config.setdefault("enabled", bool(config.get("webhook")))
    config.setdefault("events", DEFAULT_EVENTS)
    return config


def resolve_webhook(db: Session, tenant_id: str, project: Project | None = None) -> tuple[str, str]:
    cfg = resolve_config(db, tenant_id, project)
    return cfg.get("webhook", ""), cfg.get("secret", "")


def _event_enabled(config: dict[str, Any], event: str) -> bool:
    if not config.get("enabled", True):
        return False
    events = config.get("events") or DEFAULT_EVENTS
    if isinstance(events, str):
        events = [e.strip() for e in events.split(",") if e.strip()]
    for pattern in events:
        if pattern == event:
            return True
        if pattern.endswith(".*") and event.startswith(pattern[:-1]):
            return True
        if pattern == "*":
            return True
    return False


# --------------------------------------------------------------------------- #
# 发送（带重试）
# --------------------------------------------------------------------------- #
def _send_with_retry(webhook: str, payload: dict[str, Any], secret: str) -> tuple[bool, dict[str, Any], str]:
    last_error = ""
    last_resp: dict[str, Any] = {}
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = send_webhook(webhook, payload, secret=secret)
            last_resp = resp
            status_code = int(resp.get("_status_code") or 200)
            code = resp.get("code", resp.get("StatusCode", 0))
            ok = 200 <= status_code < 300 and code == 0 and "raw" not in resp
            if ok:
                return True, resp, ""
            last_error = json.dumps(resp, ensure_ascii=False)[:500]
        except Exception as exc:  # 网络/超时
            last_error = f"{type(exc).__name__}: {exc}"
        if attempt < MAX_RETRIES:
            time.sleep(RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)])
    return False, last_resp, last_error


def send_email_event(
    db: Session,
    *,
    tenant_id: str,
    event: str,
    project_name: str = "",
    run_id: str = "",
    status: str = "",
    stats: dict[str, Any] | None = None,
    error: str = "",
    text: str = "",
    force: bool = False,
) -> dict[str, Any]:
    """按租户 SMTP 配置发送邮件并记录到通知历史。"""
    from .mailer import build_mail, recipients_of, resolve_smtp, send_mail

    cfg = resolve_smtp(db, tenant_id)
    if not cfg.get("enabled"):
        return {"sent": False, "reason": "邮件通知未启用"}
    if not force and not _event_enabled({"enabled": True, "events": cfg.get("events")}, event):
        return {"sent": False, "reason": f"事件 {event} 未订阅邮件"}
    recipients = recipients_of(cfg)
    if not recipients:
        return {"sent": False, "reason": "未配置收件人"}

    if status:
        subject, text_body, html = build_mail(
            event=event,
            status=status,
            project_name=project_name,
            run_id=run_id,
            stats=stats,
            error=error,
        )
    else:
        from html import escape

        subject, text_body, html = build_mail(
            event=event,
            status="",
            project_name=project_name,
            run_id=run_id,
            stats=stats,
            error=error,
        )
        if text:
            text_body = text
            html = f"<div style=\"font-family:sans-serif\">{escape(text)}</div>"

    record = Notification(
        tenant_id=tenant_id,
        channel="email",
        event=event,
        target=",".join(recipients)[:200],
        status="sending",
        payload={"subject": subject, "text": text_body},
        run_id=run_id,
    )
    db.add(record)
    db.commit()

    ok, info = send_mail(cfg, subject, html=html, text=text_body)
    record.status = "sent" if ok else "failed"
    record.response = info[:2000] if ok else ""
    record.error = "" if ok else info[:2000]
    db.commit()
    return {"sent": ok, "status": record.status, "id": record.id, "error": "" if ok else info}


def notify_event(
    db: Session,
    *,
    tenant_id: str,
    project: Project | None,
    event: str,
    text: str = "",
    run_id: str = "",
    status: str = "",
    stats: dict[str, Any] | None = None,
    error: str = "",
    force: bool = False,
) -> dict[str, Any]:
    config = resolve_config(db, tenant_id, project)
    webhook = config.get("webhook", "")
    secret = config.get("secret", "")
    project_name = project.name if project else ""

    feishu: dict[str, Any] | None = None
    if webhook:
        # 采集完成但一条没新增、也没更新（全是未变化）——不推飞书
        no_change = (
            event == "run.completed"
            and int((stats or {}).get("created", 0) or 0) == 0
            and int((stats or {}).get("updated", 0) or 0) == 0
            and int((stats or {}).get("errors", 0) or 0) == 0
        )
        if no_change and not force:
            feishu = {"skipped": True}
        elif force or _event_enabled(config, event):
            if status:
                payload = build_run_card(
                    project_name=project_name or "-",
                    run_id=run_id,
                    status=status,
                    stats=stats or {},
                    error=error,
                )
            else:
                payload = {"msg_type": "text", "content": {"text": text or event}}

            record = Notification(
                tenant_id=tenant_id,
                channel="feishu",
                event=event,
                target=webhook[:200],
                status="sending",
                payload=payload,
                run_id=run_id,
            )
            db.add(record)
            db.commit()

            ok, resp, err = _send_with_retry(webhook, payload, secret)
            record.status = "sent" if ok else "failed"
            record.response = json.dumps(resp, ensure_ascii=False)[:2000] if resp else ""
            record.error = err[:2000]
            db.commit()
            feishu = {"sent": ok, "status": record.status, "id": record.id, "error": err}

    email_result = send_email_event(
        db,
        tenant_id=tenant_id,
        event=event,
        project_name=project_name,
        run_id=run_id,
        status=status,
        stats=stats,
        error=error,
        text=text,
        force=force,
    )

    if feishu and feishu.get("sent"):
        return {"sent": True, "channel": "feishu", **feishu}
    if email_result.get("sent"):
        return {"sent": True, "channel": "email", **email_result}
    if feishu and feishu.get("skipped"):
        return {"sent": False, "skipped": True, "reason": "无新增无变化，跳过飞书通知"}
    reasons = []
    if feishu and (feishu.get("error") or "飞书发送失败"):
        reasons.append(f"飞书：{feishu.get('error') or '发送失败'}")
    if email_result.get("reason") or email_result.get("error"):
        reasons.append(f"邮件：{email_result.get('error') or email_result.get('reason')}")
    return {"sent": False, "reason": "；".join(reasons) or "未配置飞书 Webhook 或 SMTP 邮件"}


def notify_text(db: Session, tenant_id: str, text: str) -> dict[str, Any]:
    webhook, secret = resolve_webhook(db, tenant_id)
    if not webhook:
        return {"sent": False, "reason": "未配置 Webhook"}
    ok, resp, err = _send_with_retry(webhook, {"msg_type": "text", "content": {"text": text}}, secret)
    return {"sent": ok, "response": resp, "error": err}


# --------------------------------------------------------------------------- #
# 历史
# --------------------------------------------------------------------------- #
def list_notifications(
    db: Session,
    tenant_id: str,
    *,
    page: int = 1,
    page_size: int = 20,
    status: str | None = None,
    event: str | None = None,
) -> dict[str, Any]:
    from sqlalchemy import func

    q = select(Notification).where(Notification.tenant_id == tenant_id)
    if status:
        q = q.where(Notification.status == status)
    if event:
        q = q.where(Notification.event == event)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar() or 0
    rows = db.execute(
        q.order_by(Notification.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    return {
        "items": [
            {
                "id": n.id,
                "channel": n.channel,
                "event": n.event,
                "status": n.status,
                "target": n.target,
                "error": n.error,
                "response": n.response,
                "run_id": n.run_id,
                "payload": n.payload,
                "created_at": n.created_at,
            }
            for n in rows
        ],
        "total": total,
        "page": page,
        "pageSize": page_size,
    }


def retry_notification(db: Session, tenant_id: str, notification_id: str) -> dict[str, Any]:
    record = db.get(Notification, notification_id)
    if record is None or record.tenant_id != tenant_id:
        return {"ok": False, "reason": "通知不存在"}
    webhook, secret = resolve_webhook(db, tenant_id)
    if not webhook:
        return {"ok": False, "reason": "未配置 Webhook"}
    ok, resp, err = _send_with_retry(webhook, record.payload or {}, secret)
    record.status = "sent" if ok else "failed"
    record.response = json.dumps(resp, ensure_ascii=False)[:2000] if resp else ""
    record.error = err[:2000]
    record.created_at = record.created_at
    db.commit()
    return {"ok": ok, "status": record.status, "error": err}
