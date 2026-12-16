"""FastAPI 依赖：数据库会话、身份识别、租户隔离与角色校验。

身份来源有两条：
1. Authorization: Bearer <access token>（JWT，浏览器/前端使用）
2. X-API-Token: wsp_xxx（机器调用，哈希比对）

所有路由都通过 Principal 拿到 (user, tenant)，禁止自行解析 token。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import ApiToken, Tenant, User, utcnow
from .security import decode_token, hash_api_token, role_at_least

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(slots=True)
class Principal:
    """一次请求的身份上下文。"""

    user: User
    tenant: Tenant
    via: str = "jwt"  # jwt / api_token
    scopes: list[str] = field(default_factory=list)

    @property
    def user_id(self) -> str:
        return self.user.id

    @property
    def tenant_id(self) -> str:
        return self.tenant.id

    @property
    def role(self) -> str:
        return self.user.role

    def allows(self, minimum: str) -> bool:
        return role_at_least(self.user.role, minimum)


def _not_sensitive_condition():
    """非管理员看不到 config.sensitive = true 的敏感项目。"""
    from sqlalchemy import func as _func, or_ as _or

    from .db_compat import json_value_text
    from .models import Project

    # 兼容各后端写入的布尔/数字形式：true / "true" / 1 都视为敏感
    flag = json_value_text(Project.config, "sensitive")
    return _or(flag.is_(None), _func.lower(flag).notin_(("true", "1")))


def project_owner_filter(principal: "Principal"):
    """同一租户内按创建人隔离：管理员看全部，其他人只看自己建的项目。

    返回 None 表示不做过滤（管理员），否则返回可直接 append 到 where 的条件。
    """
    from sqlalchemy import select as _select

    from .models import Project

    if principal.allows("admin"):
        return None
    from sqlalchemy import and_ as _and

    return _and(Project.created_by == principal.user_id, _not_sensitive_condition())


def visible_project_ids(principal: "Principal"):
    """给非管理员用的子查询：当前用户可见的 project id。管理员返回 None。"""
    from sqlalchemy import select as _select

    from .models import Project

    if principal.allows("admin"):
        return None
    return _select(Project.id).where(
        Project.tenant_id == principal.tenant_id,
        Project.created_by == principal.user_id,
        Project.deleted_at.is_(None),
        _not_sensitive_condition(),
    )


def ensure_project_access(db, principal: "Principal", project_id: str):
    """取项目并校验归属；无权访问按 404 处理，避免泄露项目是否存在。"""
    from sqlalchemy import select as _select

    from .models import Project

    q = _select(Project).where(
        Project.id == project_id,
        Project.tenant_id == principal.tenant_id,
        Project.deleted_at.is_(None),
    )
    flt = project_owner_filter(principal)
    if flt is not None:
        q = q.where(flt)
    project = db.scalar(q)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在或无权访问")
    return project


def _unauthorized(detail: str = "认证失败，请重新登录") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _forbidden(detail: str = "权限不足") -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _load_user(db: Session, user_id: str) -> User | None:
    if not user_id:
        return None
    return db.get(User, user_id)


def _load_tenant(db: Session, tenant_id: str) -> Tenant | None:
    if not tenant_id:
        return None
    return db.get(Tenant, tenant_id)


def _ensure_active(user: User, tenant: Tenant) -> None:
    if not user.is_active:
        raise _forbidden("账号已被停用")
    if tenant.status != "active":
        raise _forbidden("租户已被停用")


def _from_jwt(db: Session, token: str) -> Principal:
    payload = decode_token(token)
    if not payload or payload.get("typ") != "access":
        raise _unauthorized("令牌无效或已过期")
    user = _load_user(db, str(payload.get("sub") or ""))
    if user is None:
        raise _unauthorized("用户不存在")
    tenant = _load_tenant(db, user.tenant_id)
    if tenant is None:
        raise _unauthorized("租户不存在")
    tid = payload.get("tid")
    if tid and tid != tenant.id:
        raise _unauthorized("令牌与租户不匹配")
    _ensure_active(user, tenant)
    return Principal(user=user, tenant=tenant, via="jwt")


def _from_api_token(db: Session, raw: str) -> Principal:
    row = db.scalar(select(ApiToken).where(ApiToken.token_hash == hash_api_token(raw.strip())))
    if row is None:
        raise _unauthorized("API Token 无效")
    if row.expires_at is not None and row.expires_at <= utcnow():
        raise _unauthorized("API Token 已过期")
    user = _load_user(db, row.user_id)
    if user is None:
        raise _unauthorized("用户不存在")
    tenant = _load_tenant(db, row.tenant_id or user.tenant_id)
    if tenant is None:
        raise _unauthorized("租户不存在")
    if tenant.id != user.tenant_id:
        raise _unauthorized("API Token 与用户租户不匹配")
    _ensure_active(user, tenant)
    row.last_used_at = utcnow()
    db.commit()
    return Principal(user=user, tenant=tenant, via="api_token", scopes=list(row.scopes or []))


def _resolve(
    db: Session,
    credentials: HTTPAuthorizationCredentials | None,
    x_api_token: str | None,
) -> Principal:
    if credentials is not None and credentials.credentials and credentials.scheme.lower() == "bearer":
        return _from_jwt(db, credentials.credentials)
    if x_api_token:
        return _from_api_token(db, x_api_token)
    raise _unauthorized()


def get_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    x_api_token: str | None = Header(default=None, alias="X-API-Token"),
    db: Session = Depends(get_db),
) -> Principal:
    return _resolve(db, credentials, x_api_token)


def get_optional_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    x_api_token: str | None = Header(default=None, alias="X-API-Token"),
    db: Session = Depends(get_db),
) -> Principal | None:
    try:
        return _resolve(db, credentials, x_api_token)
    except HTTPException:
        return None


def get_current_user(principal: Principal = Depends(get_principal)) -> User:
    return principal.user


def get_current_tenant(principal: Principal = Depends(get_principal)) -> Tenant:
    return principal.tenant


def require_role(minimum: str = "admin") -> Callable[..., Principal]:
    """生成角色校验依赖：require_role("admin")。"""

    def _dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if not role_at_least(principal.user.role, minimum):
            raise _forbidden(f"需要 {minimum} 及以上角色")
        return principal

    return _dependency


def require_scope(scope: str) -> Callable[..., Principal]:
    """API Token 细粒度 scope 校验；JWT 登录默认放行。"""

    def _dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.via == "api_token" and principal.scopes and "*" not in principal.scopes and scope not in principal.scopes:
            raise _forbidden(f"API Token 缺少 scope: {scope}")
        return principal

    return _dependency
