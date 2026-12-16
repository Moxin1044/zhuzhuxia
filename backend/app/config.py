"""全局配置：环境变量 + 默认值。"""
from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, model_validator


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("SPIDER_DATA_DIR", BASE_DIR / "var")).resolve()


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    return default if value is None else value.strip()


def _int_env(name: str, default: int = 0) -> int:
    raw = _env(name)
    try:
        return int(raw) if raw else default
    except ValueError as exc:
        raise ValueError(f"{name} 必须为整数: {raw!r}") from exc


# 数据库后端别名 -> 归一化名称
_DB_ALIASES = {
    "sqlite": "sqlite",
    "sqlite3": "sqlite",
    "mysql": "mysql",
    "mariadb": "mysql",
    "postgres": "postgres",
    "postgresql": "postgres",
    "pg": "postgres",
}


class Settings(BaseModel):
    app_name: str = "珠珠侠"
    api_prefix: str = "/api"
    env: str = Field(default_factory=lambda: os.environ.get("SPIDER_ENV", "dev"))

    data_dir: Path = DATA_DIR
    db_path: Path = Field(default_factory=lambda: DATA_DIR / "spider.db")
    export_dir: Path = Field(default_factory=lambda: DATA_DIR / "exports")
    artifact_dir: Path = Field(default_factory=lambda: DATA_DIR / "artifacts")
    plugin_dir: Path = Field(default_factory=lambda: DATA_DIR / "plugins")

    # 数据库：sqlite（默认）/ mysql / postgres，可用 SPIDER_DB_URL 直接指定连接串
    db_backend: str = Field(default_factory=lambda: _env("SPIDER_DB_BACKEND", "sqlite") or "sqlite")
    db_url: str = Field(default_factory=lambda: _env("SPIDER_DB_URL"))
    db_host: str = Field(default_factory=lambda: _env("SPIDER_DB_HOST"))
    db_port: int = Field(default_factory=lambda: _int_env("SPIDER_DB_PORT", 0))
    db_user: str = Field(default_factory=lambda: _env("SPIDER_DB_USER", "zhuzhuxia"))
    db_password: str = Field(default_factory=lambda: _env("SPIDER_DB_PASSWORD"))
    db_name: str = Field(default_factory=lambda: _env("SPIDER_DB_NAME", "zhuzhuxia"))

    secret_key: str = Field(
        default_factory=lambda: os.environ.get("SPIDER_SECRET_KEY") or secrets.token_urlsafe(48)
    )
    # 凭据加密主密钥（32 字节 base64/hex 均可），未配置时从 secret_key 派生
    credential_key: str = Field(default_factory=lambda: os.environ.get("SPIDER_CRED_KEY", ""))

    access_token_ttl: int = 60 * 60 * 24  # 秒
    refresh_token_ttl: int = 60 * 60 * 24 * 14

    allow_signup: bool = Field(default_factory=lambda: os.environ.get("SPIDER_ALLOW_SIGNUP", "1") == "1")
    demo_mode: bool = Field(default_factory=lambda: os.environ.get("SPIDER_DEMO", "1") == "1")

    # 安全
    ssrf_block_private: bool = Field(
        default_factory=lambda: os.environ.get("SPIDER_SSRF_BLOCK_PRIVATE", "1") == "1"
    )
    ssrf_allow_hosts: list[str] = Field(
        default_factory=lambda: [
            h.strip().lower()
            for h in (os.environ.get("SPIDER_SSRF_ALLOW_HOSTS") or "").split(",")
            if h.strip()
        ]
    )
    request_timeout: float = 30.0
    geoip_db: str = Field(default_factory=lambda: os.environ.get('SPIDER_GEOIP_DB', ''))
    max_requests_per_minute_default: int = 60
    max_concurrency_default: int = 3
    max_pages_default: int = 50

    # 队列
    worker_poll_interval: float = 1.0
    lease_seconds: int = 120
    heartbeat_seconds: int = 15
    max_attempts_default: int = 3

    # 浏览器
    playwright_enabled: bool = Field(
        default_factory=lambda: os.environ.get("SPIDER_PLAYWRIGHT", "1") == "1"
    )
    playwright_headless: bool = True
    browser_max_instances: int = 2

    # OCR
    default_ocr_engine: str = Field(default_factory=lambda: os.environ.get("SPIDER_OCR", "auto"))

    # 定时
    scheduler_tick: float = 10.0

    cors_origins: list[str] = Field(default_factory=lambda: [
        origin.strip() for origin in os.environ.get(
            "SPIDER_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5555,http://localhost:5666,http://127.0.0.1:5666",
        ).split(",") if origin.strip()
    ])

    @property
    def db_kind(self) -> str:
        """归一化后的数据库类型：sqlite / mysql / postgres。"""
        if self.db_url:
            scheme = self.db_url.split("://", 1)[0].split("+", 1)[0].strip().lower()
            kind = _DB_ALIASES.get(scheme)
            if kind is None:
                raise ValueError(f"SPIDER_DB_URL 不支持的数据库类型: {self.db_url.split('://', 1)[0]}")
            return kind
        kind = _DB_ALIASES.get(self.db_backend.strip().lower())
        if kind is None:
            raise ValueError("SPIDER_DB_BACKEND 只支持 sqlite / mysql / postgres")
        return kind

    @model_validator(mode="after")
    def validate_production_secret(self):
        if self.env.lower() in {"production", "prod"} and (
            not self.secret_key.strip()
            or "secret_key" not in self.model_fields_set and not os.environ.get("SPIDER_SECRET_KEY", "").strip()
        ):
            raise ValueError("生产环境必须配置固定的 SPIDER_SECRET_KEY")
        kind = self.db_kind
        if kind != "sqlite" and not self.db_url and (not self.db_user or not self.db_password):
            raise ValueError("使用 MySQL/PostgreSQL 时必须设置 SPIDER_DB_USER 和 SPIDER_DB_PASSWORD，或直接设置 SPIDER_DB_URL")
        return self

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.export_dir, self.artifact_dir, self.plugin_dir):
            p.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s


settings = get_settings()
