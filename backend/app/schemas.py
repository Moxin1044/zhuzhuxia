"""Pydantic v2 请求/响应模型：认证、用户、租户。

约定：
- 所有输出模型都从 ORM 属性构造（from_attributes=True）
- 任何响应都不得包含 password_hash / token_hash / payload_enc
- 分页统一使用 Page[T]
"""
from __future__ import annotations

from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

T = TypeVar("T")


# --------------------------------------------------------------------------- #
# 通用
# --------------------------------------------------------------------------- #
class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20


class Msg(BaseModel):
    ok: bool = True
    detail: str = ""


# --------------------------------------------------------------------------- #
# 认证
# --------------------------------------------------------------------------- #
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=190)
    password: str = Field(min_length=1, max_length=256)
    tenant: str | None = Field(default=None, description="租户 slug，仅跨租户登录时需要")
    remember: bool = False


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=8)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: "MeOut"


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=256)
    email: str = Field(default="", max_length=190)
    display_name: str = Field(default="", max_length=120)
    tenant_name: str = Field(default="", max_length=120)

    @field_validator("username")
    @classmethod
    def _clean_username(cls, value: str) -> str:
        value = value.strip()
        if not value.replace("_", "").replace("-", "").replace(".", "").isalnum():
            raise ValueError("用户名只能包含字母、数字、下划线、连字符和点")
        return value


class MeOut(ORMModel):
    id: str
    tenant_id: str
    username: str
    email: str = ""
    display_name: str = ""
    role: str = "operator"
    is_active: bool = True
    quota: dict = Field(default_factory=dict)
    last_login_at: datetime | None = None
    created_at: datetime | None = None
    tenant_name: str = ""
    tenant_slug: str = ""
    tenant_plan: str = "free"


class PasswordChange(BaseModel):
    old_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=6, max_length=256)


# --------------------------------------------------------------------------- #
# 用户
# --------------------------------------------------------------------------- #
class UserOut(ORMModel):
    id: str
    tenant_id: str
    username: str
    email: str = ""
    display_name: str = ""
    role: str = "operator"
    is_active: bool = True
    quota: dict = Field(default_factory=dict)
    last_login_at: datetime | None = None
    created_at: datetime | None = None


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=256)
    email: str = Field(default="", max_length=190)
    display_name: str = Field(default="", max_length=120)
    role: str = Field(default="operator")
    quota: dict = Field(default_factory=dict)

    @field_validator("role")
    @classmethod
    def _check_role(cls, value: str) -> str:
        allowed = {"owner", "admin", "operator", "viewer"}
        if value not in allowed:
            raise ValueError(f"role 必须是 {sorted(allowed)} 之一")
        return value


class UserUpdate(BaseModel):
    email: str | None = Field(default=None, max_length=190)
    display_name: str | None = Field(default=None, max_length=120)
    role: str | None = None
    is_active: bool | None = None
    quota: dict | None = None

    @field_validator("role")
    @classmethod
    def _check_role(cls, value: str | None) -> str | None:
        if value is None:
            return value
        allowed = {"owner", "admin", "operator", "viewer"}
        if value not in allowed:
            raise ValueError(f"role 必须是 {sorted(allowed)} 之一")
        return value


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=6, max_length=256)


# --------------------------------------------------------------------------- #
# 租户
# --------------------------------------------------------------------------- #
class TenantOut(ORMModel):
    id: str
    name: str
    slug: str
    plan: str = "free"
    status: str = "active"
    quota: dict = Field(default_factory=dict)
    settings: dict = Field(default_factory=dict)
    created_at: datetime | None = None


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(min_length=2, max_length=64)
    plan: str = Field(default="free", max_length=32)
    quota: dict = Field(default_factory=dict)

    @field_validator("slug")
    @classmethod
    def _check_slug(cls, value: str) -> str:
        value = value.strip().lower()
        if not value.replace("-", "").replace("_", "").isalnum():
            raise ValueError("slug 只能包含小写字母、数字、连字符和下划线")
        return value


class TenantUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    plan: str | None = Field(default=None, max_length=32)
    status: str | None = None
    quota: dict | None = None
    settings: dict | None = None

    @field_validator("status")
    @classmethod
    def _check_status(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if value not in {"active", "suspended"}:
            raise ValueError("status 只能是 active 或 suspended")
        return value


class TenantUsage(BaseModel):
    tenant_id: str
    users: int = 0
    projects: int = 0
    runs: int = 0
    records: int = 0
    quota: dict = Field(default_factory=dict)


# --------------------------------------------------------------------------- #
# API Token
# --------------------------------------------------------------------------- #
class ApiTokenCreate(BaseModel):
    name: str = Field(default="", max_length=120)
    scopes: list[str] = Field(default_factory=list)
    expires_in_days: int = Field(default=0, ge=0, le=3650)


class ApiTokenOut(ORMModel):
    id: str
    tenant_id: str
    user_id: str
    name: str = ""
    prefix: str = ""
    scopes: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime | None = None


class ApiTokenCreated(ApiTokenOut):
    token: str


TokenPair.model_rebuild()
