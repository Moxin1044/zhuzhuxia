"""Worker：任务消费、并发控制、资源感知、心跳、优雅退出。"""
from __future__ import annotations

import os
import signal
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from ..config import settings
from ..db import SessionLocal, init_db
from ..engine.runner import execute_run
from ..models import Run, Task, WorkerNode
from . import queue as task_queue


def _load() -> dict[str, Any]:
    load: dict[str, Any] = {"cpu": 0.0, "mem": 0.0}
    try:
        import psutil  # type: ignore

        load["cpu"] = psutil.cpu_percent(interval=None)
        load["mem"] = psutil.virtual_memory().percent
    except Exception:
        try:
            load["cpu"] = min(100.0, os.getloadavg()[0] * 100 / (os.cpu_count() or 1))
        except Exception:
            load["cpu"] = 0.0
        load["mem"] = 0.0
    return load


def _has_playwright() -> bool:
    try:
        import playwright  # noqa: F401

        return True
    except Exception:
        return False


class Worker:
    def __init__(self, *, name: str = "", concurrency: int | None = None, capabilities: list[str] | None = None) -> None:
        self.name = name or f"worker-{socket.gethostname()}-{os.getpid()}"
        self.concurrency = concurrency or max(1, int(os.environ.get("SPIDER_WORKER_CONCURRENCY", "2")))
        self.capabilities = capabilities or (
            ["http", "api", "parse", "browser"] if _has_playwright() else ["http", "api", "parse"]
        )
        self.node_id: str | None = None
        self._stop = threading.Event()
        self._running: set[str] = set()
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=self.concurrency, thread_name_prefix="spider-task")

    def register(self) -> str:
        db = SessionLocal()
        try:
            node = WorkerNode(
                name=self.name,
                hostname=socket.gethostname(),
                pid=os.getpid(),
                status="online",
                capabilities=self.capabilities,
                concurrency=self.concurrency,
                load=_load(),
            )
            db.add(node)
            db.commit()
            db.refresh(node)
            self.node_id = node.id
            return node.id
        finally:
            db.close()

    def heartbeat(self) -> None:
        db = SessionLocal()
        try:
            if not self.node_id:
                return
            node = db.get(WorkerNode, self.node_id)
            if node is None:
                return
            node.last_heartbeat = datetime.utcnow()
            with self._lock:
                running = list(self._running)
            node.running = len(running)
            node.load = _load()
            node.status = "online"
            node.concurrency = self.concurrency
            db.commit()
            for task_id in running:
                task_queue.heartbeat(db, task_id, worker_id=self.node_id or self.name)
        finally:
            db.close()

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(settings.heartbeat_seconds):
            try:
                self.heartbeat()
            except Exception:
                pass

    def _should_claim(self) -> bool:
        with self._lock:
            if len(self._running) >= self.concurrency:
                return False
        load = _load()
        return not (load.get("cpu", 0) > 95 and load.get("mem", 0) > 95)

    def _run_task(self, task_id: str, run_id: str | None) -> None:
        db = SessionLocal()
        try:
            task = db.get(Task, task_id)
            if task is None:
                return
            if task.status == "canceled":
                if run_id:
                    run = db.get(Run, run_id)
                    if run:
                        run.status = "canceled"
                        run.finished_at = datetime.utcnow()
                        db.commit()
                return
            if run_id:
                execute_run(run_id, worker_id=self.node_id or self.name, task=task)
                # execute_run 使用独立会话：刷新后兜底关闭任务，避免租约过期被反复领取
                db.expire_all()
                fresh = db.get(Task, task_id)
                if fresh is not None and fresh.status == "running":
                    run = db.get(Run, run_id)
                    fresh.status = run.status if run and run.status in ("failed", "canceled") else "completed"
                    fresh.lease_until = None
                    db.commit()
            else:
                task.status = "completed"
                db.commit()
        except Exception as exc:
            db.rollback()
            task = db.get(Task, task_id)
            if task is not None:
                task_queue.fail(db, task, exc)
        finally:
            with self._lock:
                self._running.discard(task_id)
            db.close()

    def tick(self) -> bool:
        db = SessionLocal()
        try:
            task = task_queue.claim_next(db, worker_id=self.node_id or self.name)
            if task is None:
                return False
            if task.run_id:
                run = db.get(Run, task.run_id)
                if run and run.cancel_requested:
                    task.status = "canceled"
                    task.lease_until = None
                    run.status = "canceled"
                    run.finished_at = datetime.utcnow()
                    db.commit()
                    return True
            with self._lock:
                self._running.add(task.id)
            self._executor.submit(self._run_task, task.id, task.run_id)
            return True
        finally:
            db.close()

    def run_forever(self) -> None:
        init_db()
        self.register()
        # 回收上次进程崩溃遗留的租约（断点续爬由 Run.checkpoint 支撑）
        db = SessionLocal()
        try:
            recovered = task_queue.recover_orphans(db)
            reconciled = task_queue.reconcile_finished_tasks(db)
            if recovered or reconciled:
                print(f"[worker] 回收遗留任务 {recovered} 个，关闭僵尸任务 {reconciled} 个", flush=True)
        except Exception as exc:
            print(f"[worker] 回收失败: {exc}", flush=True)
        finally:
            db.close()
        threading.Thread(target=self._heartbeat_loop, daemon=True).start()
        print(f"[worker] {self.name} 已启动，并发 {self.concurrency}，能力 {self.capabilities}", flush=True)
        try:
            while not self._stop.is_set():
                try:
                    claimed = self.tick() if self._should_claim() else False
                    if not claimed:
                        time.sleep(settings.worker_poll_interval)
                except Exception as exc:
                    print(f"[worker] tick 异常: {exc}", flush=True)
                    time.sleep(2)
        finally:
            self._executor.shutdown(wait=True)
            db = SessionLocal()
            try:
                if self.node_id:
                    node = db.get(WorkerNode, self.node_id)
                    if node:
                        node.status = "offline"
                        node.running = 0
                        db.commit()
            finally:
                db.close()

    def stop(self) -> None:
        self._stop.set()


def main() -> None:
    worker = Worker()
    signal.signal(signal.SIGINT, lambda *_: worker.stop())
    signal.signal(signal.SIGTERM, lambda *_: worker.stop())
    worker.run_forever()


if __name__ == "__main__":
    main()
