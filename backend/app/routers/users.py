"""用户管理路由：租户内的增删改查与口令重置。

权限：
- 列表/详情：operator 及以上
- 创建/修改/停用/重置密码：admin 及以上
- owner 账号只允许 owner 修改
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import Principal, get_principal, require_role
from ..models import User
from ..schemas import Page, Msg, PasswordReset, UserCreate, UserOut, UserUpdate
from ..security import hash_password
from ..services.audit import write_audit

router = APIRouter(prefix="/users", tags=["users"])


def _get_tenant_user(db: Session, tenant_id: str, user_id: str) -> User:
    user = db.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    return user


def _guard_target(principal: Principal, target: User) -> None:
    """低角色不得操作高角色，owner 只能由 owner 处理。"""
    from ..security import ROLE_LEVEL

    if target.role == "owner" and principal.role != "owner":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只有 owner 可以操作 owner 账号")
    if ROLE_LEVEL.get(target.role, 0) > ROLE_LEVEL.get(principal.role, 0):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="不能操作权限更高的账号")


@router.get("", response_model=Page[UserOut])
def list_users(
    q: str = Query(default="", max_length=120),
    role: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    principal: Principal = Depends(require_role("operator")),
    db: Session = Depends(get_db),
) -> Page[UserOut]:
    stmt = select(User).where(User.tenant_id == principal.tenant_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(User.username.ilike(like), User.email.ilike(like), User.display_name.ilike(like))
        )
    if role:
        stmt = stmt.where(User.role == role)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(User.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return Page[UserOut](
        items=[UserOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> User:
    exists = db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.tenant_id == principal.tenant_id, User.username == payload.username)
    )
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名已存在")
    if payload.role == "owner" and principal.role != "owner":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只有 owner 可以创建 owner")

    user = User(
        tenant_id=principal.tenant_id,
        username=payload.username,
        email=payload.email,
        display_name=payload.display_name or payload.username,
        password_hash=hash_password(payload.password),
        role=payload.role,
        quota=payload.quota or {},
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="user.create",
        resource_type="user",
        resource_id=user.id,
        actor=principal.user.username,
        detail={"username": user.username, "role": user.role},
        ip=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent", ""),
    )
    return user


@router.get("/{user_id}", response_model=UserOut)
def get_user(
    user_id: str,
    principal: Principal = Depends(require_role("operator")),
    db: Session = Depends(get_db),
) -> User:
    return _get_tenant_user(db, principal.tenant_id, user_id)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: str,
    payload: UserUpdate,
    principal: Principal = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> User:
    user = _get_tenant_user(db, principal.tenant_id, user_id)
    _guard_target(principal, user)
    if payload.role == "owner" and principal.role != "owner":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只有 owner 可以授予 owner")

    data = payload.model_dump(exclude_unset=True)
    for field in ("email", "display_name", "role", "is_active", "quota"):
        if field in data and data[field] is not None:
            setattr(user, field, data[field])
    if user.id == principal.user_id and user.is_active is False:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不能停用自己的账号")
    db.commit()
    db.refresh(user)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="user.update",
        resource_type="user",
        resource_id=user.id,
        actor=principal.user.username,
        detail={k: v for k, v in data.items() if k != "quota"},
    )
    return user


@router.post("/{user_id}/reset-password", response_model=Msg)
def reset_password(
    user_id: str,
    payload: PasswordReset,
    principal: Principal = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> Msg:
    user = _get_tenant_user(db, principal.tenant_id, user_id)
    _guard_target(principal, user)
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="user.reset_password",
        resource_type="user",
        resource_id=user.id,
        actor=principal.user.username,
    )
    return Msg(detail="密码已重置")


@router.delete("/{user_id}", response_model=Msg)
def deactivate_user(
    user_id: str,
    principal: Principal = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> Msg:
    user = _get_tenant_user(db, principal.tenant_id, user_id)
    if user.id == principal.user_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不能停用自己的账号")
    _guard_target(principal, user)
    user.is_active = False
    db.commit()
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="user.deactivate",
        resource_type="user",
        resource_id=user.id,
        actor=principal.user.username,
    )
    return Msg(detail="账号已停用")


# --------------------------------------------------------------------------- #
# 个人飞书机器人（任何登录用户都能配自己那份）
# --------------------------------------------------------------------------- #


@router.get("/me/feishu")
def get_my_feishu(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    user = db.get(User, principal.user_id)
    return {
        "webhook": user.feishu_webhook or "",
        "secret": user.feishu_secret or "",
        "configured": bool((user.feishu_webhook or "").strip()),
    }


@router.put("/me/feishu")
def update_my_feishu(
    payload: dict,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    user = db.get(User, principal.user_id)
    webhook = str(payload.get("webhook") or "").strip()
    if webhook and not webhook.startswith("https://"):
        raise HTTPException(status_code=400, detail="Webhook 必须是 https:// 开头")
    user.feishu_webhook = webhook[:500]
    user.feishu_secret = str(payload.get("secret") or "").strip()[:255]
    db.commit()
    return {"ok": True, "webhook": user.feishu_webhook, "configured": bool(user.feishu_webhook)}
