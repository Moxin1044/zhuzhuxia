"""SMTP 邮件通知：租户级配置（notify.smtp），支持 SSL / STARTTLS，失败可读错误。"""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Setting

DEFAULT_EVENTS = [
    "run.completed",
    "run.partial",
    "run.failed",
    "login.invalid",
    "takeover.required",
]


def resolve_smtp(db: Session, tenant_id: str) -> dict[str, Any]:
    row = db.execute(
        select(Setting).where(Setting.tenant_id == tenant_id, Setting.key == "notify.smtp")
    ).scalars().first()
    cfg: dict[str, Any] = dict(row.value) if row and isinstance(row.value, dict) else {}
    security = str(cfg.get("security") or "starttls").lower()
    cfg["security"] = security if security in {"ssl", "starttls", "none"} else "starttls"
    cfg.setdefault("enabled", False)
    cfg.setdefault("host", "")
    cfg.setdefault("port", 465 if cfg["security"] == "ssl" else 587)
    cfg.setdefault("username", "")
    cfg.setdefault("password", "")
    cfg.setdefault("from_addr", cfg.get("username") or "")
    cfg.setdefault("from_name", "珠珠侠")
    cfg.setdefault("to", [])
    cfg.setdefault("events", DEFAULT_EVENTS)
    return cfg


def recipients_of(cfg: dict[str, Any]) -> list[str]:
    raw = cfg.get("to") or []
    if isinstance(raw, str):
        raw = raw.replace(";", ",").replace("\n", ",").split(",")
    out: list[str] = []
    for item in raw:
        text = str(item).strip()
        if text and "@" in text and text not in out:
            out.append(text)
    return out


def normalize_recipients(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.replace(";", ",").replace("\n", ",").split(",")
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        text = str(item).strip()
        if text and "@" in text and text not in out:
            out.append(text)
    return out


def send_mail(
    cfg: dict[str, Any],
    subject: str,
    *,
    html: str = "",
    text: str = "",
    to: list[str] | None = None,
    timeout: float = 12.0,
) -> tuple[bool, str]:
    """同步发送邮件；返回 (ok, 说明/错误)。"""
    host = str(cfg.get("host") or "").strip()
    if not host:
        return False, "未配置 SMTP 主机"
    recipients = to or recipients_of(cfg)
    if not recipients:
        return False, "未配置收件人"
    sender = str(cfg.get("from_addr") or cfg.get("username") or "").strip()
    if not sender:
        return False, "未配置发件人地址"
    try:
        port = int(cfg.get("port") or (465 if cfg.get("security") == "ssl" else 587))
    except (TypeError, ValueError):
        return False, "端口不是合法数字"

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr((str(cfg.get("from_name") or "珠珠侠"), sender))
    message["To"] = ", ".join(recipients)
    if text:
        message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    if not text and not html:
        message.set_content(subject)

    security = str(cfg.get("security") or "starttls").lower()
    context = ssl.create_default_context()
    try:
        if security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=timeout, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=timeout)
        with server:
            server.ehlo()
            if security == "starttls":
                server.starttls(context=context)
                server.ehlo()
            username = str(cfg.get("username") or "")
            if username:
                server.login(username, str(cfg.get("password") or ""))
            server.send_message(message, to_addrs=recipients)
        return True, f"已发送至 {', '.join(recipients)}"
    except smtplib.SMTPAuthenticationError as exc:
        return False, f"认证失败：{exc}"
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        return False, f"{type(exc).__name__}: {exc}"


def build_mail(
    *,
    event: str,
    status: str,
    project_name: str,
    run_id: str,
    stats: dict[str, Any] | None = None,
    error: str = "",
) -> tuple[str, str, str]:
    """生成 (subject, text, html)。"""
    stats = stats or {}
    label = {
        "run.completed": "采集完成",
        "run.partial": "部分完成",
        "run.failed": "采集失败",
        "login.invalid": "登录态失效",
        "takeover.required": "需要人工接管",
        "test": "测试消息",
    }.get(event, event)
    subject = f"[珠珠侠] {label} · {project_name or '平台'}"
    lines = [
        f"事件：{label}（{event}）",
        f"项目：{project_name or '-'}",
    ]
    if run_id:
        lines.append(f"运行：{run_id}")
    if status:
        lines.append(f"状态：{status}")
    if stats:
        lines.append(
            "统计：新增 {added} · 更新 {updated} · 未变 {unchanged} · 失败 {errors}".format(
                added=stats.get("added", stats.get("records_added", 0)),
                updated=stats.get("updated", stats.get("records_updated", 0)),
                unchanged=stats.get("unchanged", 0),
                errors=stats.get("errors", 0),
            )
        )
    if error:
        lines.append(f"错误：{error}")
    lines.append("")
    lines.append("—— 珠珠侠 · 可视化数据采集平台")
    text = "\n".join(lines)
    html_rows = "".join(
        f"<tr><td style='padding:6px 12px;color:#64748b'>{key}</td><td style='padding:6px 12px;color:#0f172a'>{value}</td></tr>"
        for key, value in [
            ("事件", f"{label}（{event}）"),
            ("项目", project_name or "-"),
            ("运行", run_id or "-"),
            ("状态", status or "-"),
            (
                "统计",
                "新增 {a} · 更新 {u} · 未变 {n} · 失败 {e}".format(
                    a=stats.get("added", stats.get("records_added", 0)),
                    u=stats.get("updated", stats.get("records_updated", 0)),
                    n=stats.get("unchanged", 0),
                    e=stats.get("errors", 0),
                ),
            ),
            ("错误", error or "-"),
        ]
    )
    html = f"""\
<div style="font-family:-apple-system,'Segoe UI',sans-serif;max-width:560px;margin:0 auto">
  <div style="background:linear-gradient(135deg,#7c3aed,#2563eb);color:#fff;padding:18px 20px;border-radius:12px 12px 0 0">
    <div style="font-size:18px;font-weight:600">珠珠侠 · {label}</div>
    <div style="font-size:12px;opacity:.85;margin-top:4px">可视化数据采集平台</div>
  </div>
  <table style="width:100%;border-collapse:collapse;background:#fff;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 12px 12px">
    {html_rows}
  </table>
</div>"""
    return subject, text, html
