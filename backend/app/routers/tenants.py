"""租户路由：当前租户信息、用量统计、平台级租户管理。

权限：
- /tenants/current*：本租户内 admin 及以上可改，其余只读
- /tenants 列表与新建、/{tenant_id} 修改：仅 owner
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import Principal, get_principal, require_role
from ..models import Project, Record, Run, Tenant, User
from ..schemas import Page, TenantCreate, TenantOut, TenantUpdate, TenantUsage
from ..services.audit import write_audit

router = APIRouter(prefix="/tenants", tags=["tenants"])


def _usage(db: Session, tenant_id: str, quota: dict | None = None) -> TenantUsage:
    def _count(model) -> int:
        return int(
            db.scalar(select(func.count()).select_from(model).where(model.tenant_id == tenant_id))
            or 0
        )

    return TenantUsage(
        tenant_id=tenant_id,
        users=_count(User),
        projects=_count(Project),
        runs=_count(Run),
        records=_count(Record),
        quota=quota or {},
    )


@router.get("/current", response_model=TenantOut)
def get_current_tenant(principal: Principal = Depends(get_principal)) -> Tenant:
    return principal.tenant


@router.patch("/current", response_model=TenantOut)
def update_current_tenant(
    payload: TenantUpdate,
    principal: Principal = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> Tenant:
    tenant = db.get(Tenant, principal.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="租户不存在")
    data = payload.model_dump(exclude_unset=True)
    if "status" in data and data["status"] is not None and principal.role != "owner":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只有 owner 可以变更租户状态")
    for field in ("name", "plan", "quota", "settings"):
        if field in data and data[field] is not None:
            setattr(tenant, field, data[field])
    db.commit()
    db.refresh(tenant)
    write_audit(
        db,
        tenant_id=tenant.id,
        user_id=principal.user_id,
        action="tenant.update",
        resource_type="tenant",
        resource_id=tenant.id,
        actor=principal.user.username,
        detail={k: v for k, v in data.items() if k != "settings"},
    )
    return tenant


@router.get("/current/usage", response_model=TenantUsage)
def current_usage(
    principal: Principal = Depends(require_role("operator")),
    db: Session = Depends(get_db),
) -> TenantUsage:
    return _usage(db, principal.tenant_id, principal.tenant.quota)


@router.get("", response_model=Page[TenantOut])
def list_tenants(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    principal: Principal = Depends(require_role("owner")),
    db: Session = Depends(get_db),
) -> Page[TenantOut]:
    total = db.scalar(select(func.count()).select_from(Tenant)) or 0
    rows = db.scalars(
        select(Tenant).order_by(Tenant.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return Page[TenantOut](
        items=[TenantOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=TenantOut, status_code=status.HTTP_201_CREATED)
def create_tenant(
    payload: TenantCreate,
    request: Request,
    principal: Principal = Depends(require_role("owner")),
    db: Session = Depends(get_db),
) -> Tenant:
    if not settings.allow_signup and principal.role != "owner":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前环境未开放新建租户")
    exists = db.scalar(select(Tenant).where(Tenant.slug == payload.slug))
    if exists is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="slug 已被占用")

    tenant = Tenant(
        name=payload.name,
        slug=payload.slug,
        plan=payload.plan,
        status="active",
        quota=payload.quota or {},
        settings={},
    )
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    write_audit(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        action="tenant.create",
        resource_type="tenant",
        resource_id=tenant.id,
        actor=principal.user.username,
        detail={"name": tenant.name, "slug": tenant.slug},
        ip=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent", ""),
    )
    return tenant


@router.get("/{tenant_id}", response_model=TenantOut)
def get_tenant(
    tenant_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Tenant:
    if tenant_id != principal.tenant_id and principal.role != "owner":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看其他租户")
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="租户不存在")
    return tenant


@router.patch("/{tenant_id}", response_model=TenantOut)
def update_tenant(
    tenant_id: str,
    payload: TenantUpdate,
    principal: Principal = Depends(require_role("owner")),
    db: Session = Depends(get_db),
) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="租户不存在")
    data = payload.model_dump(exclude_unset=True)
    for field in ("name", "plan", "status", "quota", "settings"):
        if field in data and data[field] is not None:
            setattr(tenant, field, data[field])
    db.commit()
    db.refresh(tenant)
    write_audit(
        db,
        tenant_id=tenant.id,
        user_id=principal.user_id,
        action="tenant.update",
        resource_type="tenant",
        resource_id=tenant.id,
        actor=principal.user.username,
        detail={k: v for k, v in data.items() if k != "settings"},
    )
    return tenant


@router.get("/{tenant_id}/usage", response_model=TenantUsage)
def tenant_usage(
    tenant_id: str,
    principal: Principal = Depends(require_role("owner")),
    db: Session = Depends(get_db),
) -> TenantUsage:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="租户不存在")
    return _usage(db, tenant.id, tenant.quota)
