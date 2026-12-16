"""认证路由：登录 / 刷新 / 当前身份 / 改密 / API Token 管理。"""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import Principal, get_principal
from ..models import ApiToken, Tenant, User, utcnow
from ..schemas import (
    ApiTokenCreate,
    ApiTokenCreated,
    ApiTokenOut,
    LoginRequest,
    MeOut,
    Msg,
    PasswordChange,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
)
from ..security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    new_api_token,
    verify_password,
)
from ..services.audit import write_audit

router = APIRouter(prefix="/auth", tags=["auth"])


def _me(user: User, tenant: Tenant) -> MeOut:
    return MeOut(
        id=user.id,
        tenant_id=user.tenant_id,
        username=user.username,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        is_active=user.is_active,
        quota=user.quota or {},
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        tenant_name=tenant.name,
        tenant_slug=tenant.slug,
        tenant_plan=tenant.plan,
    )


def _issue(user: User, tenant: Tenant) -> TokenPair:
    return TokenPair(
        access_token=create_access_token(user_id=user.id, tenant_id=tenant.id, role=user.role),
        refresh_token=create_refresh_token(user_id=user.id, tenant_id=tenant.id),
        expires_in=settings.access_token_ttl,
        user=_me(user, tenant),
    )


def _client(request: Request) -> tuple[str, str]:
    ip = request.client.host if request.client else ""
    return ip, request.headers.get("user-agent", "")


@router.post("/login", response_model=TokenPair)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenPair:
    stmt = select(User).where(User.username == payload.username.strip())
    if payload.tenant:
        stmt = stmt.join(Tenant, Tenant.id == User.tenant_id).where(Tenant.slug == payload.tenant)
    candidates = list(db.scalars(stmt).all())
    if not candidates:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    if len(candidates) > 1:
        default = [u for u in candidates if u.tenant_id and _tenant_slug(db, u.tenant_id) == "default"]
        if len(default) != 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该用户名存在于多个租户，请指定 tenant",
            )
        candidates = default

    user = candidates[0]
    if not verify_password(payload.password, user.password_hash):
        write_audit(
            db,
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="auth.login_failed",
            resource_type="user",
            resource_id=user.id,
            actor=user.username,
            ip=_client(request)[0],
            user_agent=_client(request)[1],
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号已被停用")

    tenant = db.get(Tenant, user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="租户不存在")
    if tenant.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="租户已被停用")

    user.last_login_at = utcnow()
    db.commit()
    write_audit(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="auth.login",
        resource_type="user",
        resource_id=user.id,
        actor=user.username,
        ip=_client(request)[0],
        user_agent=_client(request)[1],
    )
    return _issue(user, tenant)


def _tenant_slug(db: Session, tenant_id: str) -> str:
    tenant = db.get(Tenant, tenant_id)
    return tenant.slug if tenant else ""


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> TokenPair:
    if not settings.allow_signup:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前环境未开放注册")

    tenant = db.scalar(select(Tenant).where(Tenant.slug == "default"))
    if payload.tenant_name:
        slug = payload.tenant_name.strip().lower().replace(" ", "-")
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
        if tenant is None:
            tenant = Tenant(name=payload.tenant_name.strip(), slug=slug, plan="free")
            db.add(tenant)
            db.flush()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="租户不存在")

    exists = db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.tenant_id == tenant.id, User.username == payload.username)
    )
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名已被占用")

    is_first = not db.scalar(
        select(func.count()).select_from(User).where(User.tenant_id == tenant.id)
    )
    user = User(
        tenant_id=tenant.id,
        username=payload.username,
        email=payload.email or "",
        password_hash=hash_password(payload.password),
        display_name=payload.display_name or payload.username,
        role="owner" if is_first else "operator",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    write_audit(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="auth.register",
        resource_type="user",
        resource_id=user.id,
        actor=user.username,
        ip=_client(request)[0],
        user_agent=_client(request)[1],
    )
    return _issue(user, tenant)


@router.post("/refresh", response_model=TokenPair)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenPair:
    data = decode_token(payload.refresh_token)
    if not data or data.get("typ") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="刷新令牌无效或已过期")
    user = db.get(User, str(data.get("sub") or ""))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不可用")
    tenant = db.get(Tenant, user.tenant_id)
    if tenant is None or tenant.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="租户不可用")
    return _issue(user, tenant)


@router.get("/me", response_model=MeOut)
def me(principal: Principal = Depends(get_principal)) -> MeOut:
    return _me(principal.user, principal.tenant)


@router.post("/logout", response_model=Msg)
def logout(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Msg:
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="auth.logout",
        resource_type="user",
        resource_id=principal.user_id,
        actor=principal.user.username,
    )
    return Msg(detail="已退出登录")


@router.post("/change-password", response_model=Msg)
def change_password(
    payload: PasswordChange,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Msg:
    user = db.get(User, principal.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    if not verify_password(payload.old_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="原密码不正确")
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=user.id,
        action="auth.change_password",
        resource_type="user",
        resource_id=user.id,
        actor=user.username,
    )
    return Msg(detail="密码已更新")


# --------------------------------------------------------------------------- #
# API Token
# --------------------------------------------------------------------------- #
@router.get("/api-tokens", response_model=list[ApiTokenOut])
def list_api_tokens(
    principal: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[ApiToken]:
    rows = db.scalars(
        select(ApiToken)
        .where(ApiToken.tenant_id == principal.tenant_id, ApiToken.user_id == principal.user_id)
        .order_by(ApiToken.created_at.desc())
    ).all()
    return list(rows)


@router.post("/api-tokens", response_model=ApiTokenCreated, status_code=status.HTTP_201_CREATED)
def create_api_token(
    payload: ApiTokenCreate,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> ApiTokenCreated:
    if principal.via != 'jwt':
        raise HTTPException(status_code=403, detail='管理 API Token 需要使用登录凭证')
    raw, prefix, token_hash = new_api_token()
    row = ApiToken(
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        name=payload.name,
        prefix=prefix,
        token_hash=token_hash,
        scopes=payload.scopes,
        expires_at=utcnow() + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="auth.api_token.create",
        resource_type="api_token",
        resource_id=row.id,
        actor=principal.user.username,
    )
    return ApiTokenCreated(
        id=row.id,
        tenant_id=row.tenant_id,
        user_id=row.user_id,
        name=row.name,
        prefix=row.prefix,
        scopes=list(row.scopes or []),
        expires_at=row.expires_at,
        last_used_at=row.last_used_at,
        created_at=row.created_at,
        token=raw,
    )


@router.delete("/api-tokens/{token_id}", response_model=Msg)
def delete_api_token(
    token_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Msg:
    if principal.via != 'jwt':
        raise HTTPException(status_code=403, detail='管理 API Token 需要使用登录凭证')
    row = db.get(ApiToken, token_id)
    if row is None or row.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token 不存在")
    if row.user_id != principal.user_id and principal.role not in {"owner", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权删除该 Token")
    db.delete(row)
    db.commit()
    return Msg(detail="已删除")
