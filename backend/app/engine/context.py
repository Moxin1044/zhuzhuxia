"""执行上下文：状态、统计、限速、断点、取消、日志。"""
from __future__ import annotations

import time
from copy import deepcopy
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from ..config import settings
from ..models import Project, Run, RunEvent, Tenant
from ..services.limiter import concurrency_gate, limiter
from ..services.ssrf import validate_url


class RunCanceled(Exception):
    """用户取消任务。"""


class EngineUnavailable(RuntimeError):
    """引擎不可用（未安装依赖等）。"""


class RunContext:
    def __init__(
        self,
        db: Session,
        run: Run,
        project: Project,
        tenant: Tenant | None,
        params: dict[str, Any] | None = None,
    ) -> None:
        self.db = db
        self.run = run
        self.project = project
        self.tenant = tenant
        self.params = params or run.params or {}
        self.state: dict[str, Any] = {}
        self.items: list[dict[str, Any]] = []
        self.pages = 0
        self.requests = 0
        self.started = time.monotonic()
        self.checkpoint: dict[str, Any] = dict(run.checkpoint or {})
        self.processed_urls: set[str] = set(self.checkpoint.get("processed_urls", []))
        self.seen_keys: set[str] = set(self.checkpoint.get("seen_keys", []))
        self.cursor_state: dict[str, Any] = dict(self.checkpoint.get("cursors", {}))
        self.logs: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []
        self.current_node: str = ""
        self.node_status: dict[str, str] = {}
        self.stats = {
            "created": 0,
            "updated": 0,
            "unchanged": 0,
            "skipped": 0,
            "errors": 0,
            "pages": 0,
            "requests": 0,
            "items": 0,
            "duration_ms": 0,
        }
        cfg = project.config or {}
        limits = cfg.get("limits") or {}
        self.limits = {
            "rpm": int(limits.get("rpm", settings.max_requests_per_minute_default)),
            "concurrency": int(limits.get("concurrency", settings.max_concurrency_default)),
            "max_pages": int(limits.get("max_pages", settings.max_pages_default)),
            "delay_ms": int(limits.get("delay_ms", 300)),
            "max_items": int(limits.get("max_items", 0)),
        }
        self.data_policy = cfg.get("data_policy") or {}

    # ------------------------------------------------------------------ #
    # 日志 / 事件
    # ------------------------------------------------------------------ #
    def emit(self, message: str, *, level: str = "info", node_id: str | None = None, data: dict | None = None) -> None:
        entry = {
            "ts": datetime.utcnow().isoformat(timespec="seconds"),
            "level": level,
            "node": node_id or self.current_node,
            "message": message[:2000],
            "data": data or {},
        }
        self.logs.append(entry)
        if len(self.logs) > 500:
            self.logs = self.logs[-500:]
        try:
            self.db.add(
                RunEvent(
                    run_id=self.run.id,
                    tenant_id=self.run.tenant_id,
                    level=level,
                    node_id=entry["node"],
                    message=entry["message"],
                    data=entry["data"],
                )
            )
            self.db.commit()
        except Exception:
            self.db.rollback()

    def mark(self, node_id: str, status: str) -> None:
        self.node_status[node_id] = status
        self.current_node = node_id

    # ------------------------------------------------------------------ #
    # 取消 / 断点
    # ------------------------------------------------------------------ #
    def check_cancel(self) -> None:
        try:
            self.db.refresh(self.run, ["cancel_requested", "status"])
        except Exception:
            return
        if self.run.cancel_requested or self.run.status == "canceled":
            raise RunCanceled("任务已被用户取消")

    def save_checkpoint(self, extra: dict | None = None) -> None:
        self.checkpoint.update(
            {
                "processed_urls": list(self.processed_urls)[-5000:],
                "seen_keys": list(self.seen_keys)[-5000:],
                "cursors": self.cursor_state,
                "pages": self.pages,
                "node_status": self.node_status,
                "state": {k: v for k, v in self.state.items() if isinstance(v, (str, int, float, bool, list, dict))},
                "updated_at": datetime.utcnow().isoformat(timespec="seconds"),
            }
        )
        if extra:
            self.checkpoint.update(extra)
        self.run.checkpoint = deepcopy(self.checkpoint)
        self.run.stats = self.snapshot_stats()
        self.run.logs = {"events": self.logs[-200:]}
        self.run.heartbeat_at = datetime.utcnow()
        self.db.commit()

    def snapshot_stats(self) -> dict[str, Any]:
        self.stats.update(
            {
                "pages": self.pages,
                "requests": self.requests,
                "items": len(self.items),
                "duration_ms": int((time.monotonic() - self.started) * 1000),
            }
        )
        return dict(self.stats)

    # ------------------------------------------------------------------ #
    # 网络限速 / SSRF
    # ------------------------------------------------------------------ #
    def guard_url(self, url: str, *, allow_private: bool | None = None) -> str:
        host = (urlsplit(url).hostname or "").lower()
        allow_private = self.data_policy.get("allow_private_ip", False) if allow_private is None else allow_private
        validate_url(
            url,
            allow_private=allow_private,
            allow_hosts=settings.ssrf_allow_hosts,
        )
        return host

    def throttle(self, url: str) -> None:
        host = urlsplit(url).hostname or "unknown"
        key = f"{self.run.tenant_id}:{host}"
        if not limiter.db_hit(self.run.tenant_id, host, self.limits["rpm"]):
            limiter.wait(key, self.limits["rpm"], timeout=self.limits["rpm"] * 2)
        else:
            limiter.wait(key, self.limits["rpm"], timeout=5)
        if self.limits["delay_ms"]:
            time.sleep(self.limits["delay_ms"] / 1000.0)

    def domain_gate(self, url: str):
        host = urlsplit(url).hostname or "unknown"
        return concurrency_gate.acquire(f"{self.run.tenant_id}:{host}", self.limits["concurrency"])

    def budget_left(self) -> bool:
        if self.limits["max_pages"] and self.pages >= self.limits["max_pages"]:
            return False
        if self.limits["max_items"] and len(self.items) >= self.limits["max_items"]:
            return False
        return True

    # ------------------------------------------------------------------ #
    def record_error(self, node_id: str, exc: BaseException | str) -> None:
        self.stats["errors"] += 1
        msg = str(exc)
        self.errors.append({"node": node_id, "error": msg[:1000]})
        self.emit(f"节点异常: {msg[:300]}", level="error", node_id=node_id)

    def export_state(self) -> dict[str, Any]:
        return {
            "stats": self.snapshot_stats(),
            "logs": self.logs[-200:],
            "node_status": self.node_status,
            "checkpoint": self.checkpoint,
        }
