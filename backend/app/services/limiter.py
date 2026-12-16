"""限速与并发：多维令牌桶（租户/域名）+ 数据库分布式窗口计数。"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..config import settings
from ..db import engine
from ..models import RateCounter

# 每个引擎只做一次建表检查（测试会注入独立引擎，所以按引擎对象去重）
_rate_table_lock = threading.Lock()
_rate_table_ready: list = []


def _ensure_rate_table() -> None:
    with _rate_table_lock:
        if any(eng is engine for eng in _rate_table_ready):
            return
        try:
            RateCounter.metadata.create_all(bind=engine, checkfirst=True)
        except SQLAlchemyError:
            from sqlalchemy import inspect as sa_inspect

            # 多进程同时启动可能撞上“表已存在”，确认存在即视为就绪
            if not sa_inspect(engine).has_table(RateCounter.__tablename__):
                raise
        _rate_table_ready.append(engine)


# --------------------------------------------------------------------------- #
# 进程内令牌桶
# --------------------------------------------------------------------------- #
@dataclass
class TokenBucket:
    rate_per_minute: int
    capacity: float = field(init=False)
    tokens: float = field(init=False)
    updated: float = field(init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        self.capacity = max(1.0, self.rate_per_minute / 6.0)
        self.tokens = self.capacity
        self.updated = time.monotonic()

    def take(self, amount: float = 1.0, timeout: float = 30.0) -> bool:
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                now = time.monotonic()
                rate = max(self.rate_per_minute, 1) / 60.0
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * rate)
                self.updated = now
                if self.tokens >= amount:
                    self.tokens -= amount
                    return True
                wait = (amount - self.tokens) / rate
            if time.monotonic() + wait > deadline:
                return False
            time.sleep(min(wait, 0.5))


class Limiter:
    def __init__(self) -> None:
        self._buckets: dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    def bucket(self, key: str, rate_per_minute: int) -> TokenBucket:
        with self._lock:
            b = self._buckets.get(key)
            if b is None or b.rate_per_minute != rate_per_minute:
                b = TokenBucket(rate_per_minute)
                self._buckets[key] = b
            return b

    def wait(self, key: str, rate_per_minute: int, timeout: float = 30.0) -> None:
        self.bucket(key, rate_per_minute).take(1.0, timeout=timeout)

    # 分布式窗口计数（跨进程共享；SQLite / MySQL / PostgreSQL 通用）
    def db_hit(self, tenant_id: str, domain: str, limit_per_minute: int) -> bool:
        window = int(time.time() // 60)
        key = f"{tenant_id}:{domain}:{window}"
        _ensure_rate_table()
        with engine.begin() as conn:
            row = conn.execute(select(RateCounter.hits).where(RateCounter.key == key)).first()
            if row is None:
                try:
                    # 嵌套事务（SAVEPOINT）保证并发插入冲突后外层事务仍可用
                    with conn.begin_nested():
                        conn.execute(
                            insert(RateCounter).values(key=key, window_start=window, hits=1)
                        )
                    return True
                except IntegrityError:
                    row = conn.execute(
                        select(RateCounter.hits).where(RateCounter.key == key)
                    ).first()
                    if row is None:
                        return True
            if row[0] >= limit_per_minute:
                return False
            conn.execute(
                update(RateCounter)
                .where(RateCounter.key == key)
                .values(hits=RateCounter.hits + 1)
            )
            return True


limiter = Limiter()


class ConcurrencyGate:
    """域名级并发闸门（进程内）。"""

    def __init__(self) -> None:
        self._sems: dict[str, threading.Semaphore] = {}
        self._lock = threading.Lock()

    def acquire(self, key: str, limit: int, timeout: float = 30.0) -> threading.Semaphore:
        with self._lock:
            sem = self._sems.get(key)
            if sem is None or getattr(sem, "_limit", None) != limit:
                sem = threading.Semaphore(max(1, limit))
                sem._limit = limit  # type: ignore[attr-defined]
                self._sems[key] = sem
        if not sem.acquire(timeout=timeout):
            raise TimeoutError(f"并发闸门等待超时: {key}")
        return sem


concurrency_gate = ConcurrencyGate()
