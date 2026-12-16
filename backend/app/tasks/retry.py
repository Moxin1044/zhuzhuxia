"""错误分类与重试策略。"""
from __future__ import annotations

import random
from dataclasses import dataclass

import httpx


ERROR_CLASSES = {
    "network": "网络异常（连接/超时/DNS）",
    "http_5xx": "服务端错误 5xx",
    "http_4xx": "客户端错误 4xx",
    "rate_limited": "限流 429",
    "blocked": "反爬拦截 / 需要登录",
    "parse": "解析错误",
    "resource": "资源耗尽",
    "auth": "认证失败",
    "invalid": "配置/参数错误",
    "canceled": "用户取消",
    "unknown": "未知错误",
}

# 可重试的错误类型
RETRYABLE = {"network", "http_5xx", "rate_limited", "resource", "unknown"}
NON_RETRYABLE = {"http_4xx", "parse", "auth", "invalid", "canceled"}
# 有限重试（需要先修复状态，例如换代理/重新登录）
CONDITIONAL = {"blocked"}


@dataclass
class RetryDecision:
    retry: bool
    error_class: str
    delay: float
    reason: str


def classify_exception(exc: BaseException) -> str:
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    if isinstance(exc, httpx.HTTPStatusError):
        return classify_status(exc.response.status_code)
    if isinstance(exc, httpx.TimeoutException):
        return "network"
    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError, httpx.RemoteProtocolError)):
        return "network"
    if isinstance(exc, (MemoryError, RecursionError)):
        return "resource"
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return "invalid"
    if "captcha" in text or "login required" in text or "403" in text and "forbidden" in text:
        return "blocked"
    if "timeout" in name or "timeout" in text:
        return "network"
    if "cancel" in text:
        return "canceled"
    if "parse" in name or "selector" in text or "extract" in text:
        return "parse"
    return "unknown"


def classify_status(status: int) -> str:
    if status == 429:
        return "rate_limited"
    if status in (401, 403):
        return "blocked" if status == 403 else "auth"
    if 400 <= status < 500:
        return "http_4xx"
    if 500 <= status < 600:
        return "http_5xx"
    return "unknown"


def backoff(attempt: int, error_class: str) -> float:
    base = 2 ** max(0, min(attempt, 8))
    if error_class == "rate_limited":
        base = max(base, 30)
    elif error_class == "network":
        base = max(2, base / 2)
    jitter = random.uniform(0, base * 0.3)
    return min(600.0, base + jitter)


def decide(exc: BaseException | None, *, status: int | None = None, attempts: int, max_attempts: int) -> RetryDecision:
    error_class = classify_status(status) if status else (classify_exception(exc) if exc else "unknown")
    if error_class == "canceled":
        return RetryDecision(False, error_class, 0, "任务已取消，立即终止")
    if attempts >= max_attempts:
        return RetryDecision(False, error_class, 0, f"已达最大重试次数 {max_attempts}")
    if error_class in NON_RETRYABLE:
        return RetryDecision(False, error_class, 0, f"{ERROR_CLASSES.get(error_class, error_class)} 不重试")
    if error_class in CONDITIONAL and attempts >= 1:
        # 拦截类错误：重试 1 次，等待新会话
        return RetryDecision(False, error_class, 0, "需要重新登录/更换会话后才可继续")
    return RetryDecision(True, error_class, backoff(attempts, error_class), ERROR_CLASSES.get(error_class, error_class))
