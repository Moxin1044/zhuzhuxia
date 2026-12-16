"""首次启动种子数据：默认租户 + 所有者账号。

幂等：已存在则跳过，绝不覆盖已有口令。由 main.lifespan 调用 ensure_seed()。
"""
from __future__ import annotations

import os
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal
from .models import DomainPolicy, Tenant, User
from .security import hash_password

DEFAULT_TENANT_SLUG = "default"
DEFAULT_TENANT_NAME = "珠珠侠"
DEFAULT_OWNER_USERNAME = os.environ.get("SPIDER_ADMIN_USER", "admin")
DEFAULT_OWNER_PASSWORD = os.environ.get("SPIDER_ADMIN_PASSWORD", "admin123")

DEMO_OPERATOR_USERNAME = "demo"
DEMO_OPERATOR_PASSWORD = "demo123"


def _get_or_create_tenant(db: Session) -> tuple[Tenant, bool]:
    tenant = db.scalar(select(Tenant).where(Tenant.slug == DEFAULT_TENANT_SLUG))
    if tenant is not None:
        return tenant, False
    tenant = Tenant(
        name=DEFAULT_TENANT_NAME,
        slug=DEFAULT_TENANT_SLUG,
        plan="pro" if settings.demo_mode else "free",
        status="active",
        quota={
            "records": 1_000_000 if settings.demo_mode else 50_000,
        },
        settings={"timezone": "Asia/Shanghai", "locale": "zh-CN"},
    )
    db.add(tenant)
    db.flush()
    return tenant, True


def _ensure_user(
    db: Session,
    *,
    tenant: Tenant,
    username: str,
    password: str,
    role: str,
    display_name: str,
    email: str = "",
) -> tuple[User, bool]:
    user = db.scalar(
        select(User).where(User.tenant_id == tenant.id, User.username == username)
    )
    if user is not None:
        return user, False
    user = User(
        tenant_id=tenant.id,
        username=username,
        email=email or f"{username}@example.local",
        password_hash=hash_password(password),
        display_name=display_name,
        role=role,
        is_active=True,
        quota={},
    )
    db.add(user)
    db.flush()
    return user, True


def _ensure_domain_policy(db: Session, tenant: Tenant, domain: str) -> bool:
    policy = db.scalar(
        select(DomainPolicy).where(
            DomainPolicy.tenant_id == tenant.id, DomainPolicy.domain == domain
        )
    )
    if policy is not None:
        return False
    db.add(
        DomainPolicy(
            tenant_id=tenant.id,
            domain=domain,
            requests_per_minute=settings.max_requests_per_minute_default,
            concurrency=settings.max_concurrency_default,
            max_pages=settings.max_pages_default,
            delay_ms=300,
            allow_private_ip=False,
            respect_robots=True,
            allowed=True,
        )
    )
    return True


def ensure_seed(db: Session | None = None) -> dict:
    """创建默认租户与账号；返回本次实际新建的对象摘要。"""
    own_session = db is None
    session = db or SessionLocal()
    summary: dict = {"tenant": False, "owner": False, "demo": False, "policy": False}
    try:
        tenant, tenant_created = _get_or_create_tenant(session)
        summary["tenant"] = tenant_created

        owner, owner_created = _ensure_user(
            session,
            tenant=tenant,
            username=DEFAULT_OWNER_USERNAME,
            password=DEFAULT_OWNER_PASSWORD,
            role="owner",
            display_name="平台管理员",
        )
        summary["owner"] = owner_created
        if owner_created and DEFAULT_OWNER_PASSWORD == "admin123":
            summary["default_password"] = True

        if settings.demo_mode:
            demo, demo_created = _ensure_user(
                session,
                tenant=tenant,
                username=DEMO_OPERATOR_USERNAME,
                password=DEMO_OPERATOR_PASSWORD,
                role="operator",
                display_name="演示账号",
            )
            summary["demo"] = demo_created

        summary["policy"] = _ensure_domain_policy(session, tenant, "example.com")

        # 兼容历史租户和用户：移除旧的数量配额，不触碰记录量及并发设置。
        from .services.quotas import effective_quota
        for model in (Tenant, User):
            for row in session.scalars(select(model)):
                quota = effective_quota(row.quota)
                if quota != row.quota:
                    row.quota = quota
        session.commit()
        summary["tenant_id"] = tenant.id
        summary["owner_id"] = owner.id
        return summary
    except Exception:
        session.rollback()
        raise
    finally:
        if own_session:
            session.close()


def random_password(length: int = 16) -> str:
    """生成随机强口令（供 CLI/运维使用）。"""
    return secrets.token_urlsafe(length)[:length]


if __name__ == "__main__":  # pragma: no cover - 手工初始化入口
    from .db import init_db

    init_db()
    print(ensure_seed())
