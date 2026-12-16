"""会话路由：登录态管理、有效性检查、登录事件、人工接管（验证码 / MFA）。"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import LoginEvent, LoginProfile, Project, TakeoverSession, utcnow
from ..services.audit import write_audit
from ..services.login_state import check_profile, load_login_payload, store_login_payload
from ..services.secrets import mask
from .system import CurrentUserDep, client_meta


router = APIRouter(prefix="/sessions", tags=["sessions"])

MODES = ("cookie", "token", "storage", "credentials")
PROFILE_STATUS = ("valid", "invalid", "expired", "unknown", "error")
TAKEOVER_REASONS = ("captcha", "mfa", "login", "consent", "other")


# --------------------------------------------------------------------------- #
# 载荷
# --------------------------------------------------------------------------- #
class LoginProfileIn(BaseModel):
    name: str = ""
    site: str = ""
    mode: str = "cookie"
    payload: dict[str, Any] = Field(default_factory=dict)
    check_url: str = ""
    check_type: str = "text"
    check_expr: str = ""
    check_interval: int = Field(default=1800, ge=0, le=86400 * 7)
    visibility: str = "private"


class LoginProfilePatch(BaseModel):
    name: str | None = None
    site: str | None = None
    mode: str | None = None
    payload: dict[str, Any] | None = None
    check_url: str | None = None
    check_type: str | None = None
    check_expr: str | None = None
    check_interval: int | None = Field(default=None, ge=0, le=86400 * 7)
    visibility: str | None = None


class TakeoverIn(BaseModel):
    run_id: str = Field(min_length=1, max_length=32)
    profile_id: str | None = None
    url: str = ""
    reason: str = "captcha"
    screenshot: str = ""
    ttl_seconds: int = Field(default=900, ge=60, le=86400)


class TakeoverResultIn(BaseModel):
    result: dict[str, Any] = Field(default_factory=dict)
    note: str = ""


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
def profile_out(p: LoginProfile, *, reveal: bool = False) -> dict[str, Any]:
    payload = load_login_payload(p) if reveal else {}
    return {
        "id": p.id,
        "name": p.name,
        "site": p.site,
        "mode": p.mode,
        "status": p.status,
        "checkUrl": p.check_url,
        "checkType": p.check_type,
        "checkExpr": p.check_expr,
        "checkInterval": p.check_interval,
        "lastCheckAt": p.last_check_at,
        "lastCheckResult": p.last_check_result or {},
        "expiresAt": p.expires_at,
        "ownerId": p.owner_id,
        "visibility": p.visibility,
        "hasPayload": bool(p.payload_enc),
        "payloadPreview": mask(p.payload_enc, keep=6) if p.payload_enc else "",
        "payload": payload,
        "createdAt": p.created_at,
        "updatedAt": p.updated_at,
    }


def get_profile(db: Session, tenant_id: str, profile_id: str) -> LoginProfile:
    row = db.get(LoginProfile, profile_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "登录态不存在")
    return row


def get_takeover(db: Session, tenant_id: str, takeover_id: str) -> TakeoverSession:
    row = db.get(TakeoverSession, takeover_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "接管会话不存在")
    return row


def takeover_out(t: TakeoverSession, *, with_shot: bool = False) -> dict[str, Any]:
    data = {
        "id": t.id,
        "runId": t.run_id,
        "profileId": t.profile_id,
        "url": t.url,
        "reason": t.reason,
        "status": t.status,
        "claimedBy": t.claimed_by,
        "result": t.result or {},
        "expiresAt": t.expires_at,
        "createdAt": t.created_at,
        "updatedAt": t.updated_at,
    }
    if with_shot:
        data["screenshot"] = t.screenshot
    return data


# --------------------------------------------------------------------------- #
# 登录态
# --------------------------------------------------------------------------- #
@router.get("/profiles", summary="登录态列表")
def list_profiles(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    site: str | None = Query(default=None),
    status_: str | None = Query(default=None, alias="status"),
    include_team: bool = Query(default=True),
) -> dict[str, Any]:
    cond = [LoginProfile.tenant_id == user.tenant_id]
    if status_:
        cond.append(LoginProfile.status == status_)
    if site:
        cond.append(LoginProfile.site.ilike(f"%{site}%"))
    rows = db.execute(
        select(LoginProfile).where(*cond).order_by(LoginProfile.updated_at.desc())
    ).scalars().all()
    items = []
    for row in rows:
        if row.visibility == "private" and row.owner_id not in (None, user.user_id):
            continue
        if row.visibility == "team" and not include_team:
            continue
        items.append(profile_out(row))
    return {"items": items, "total": len(items)}


@router.post("/profiles", status_code=status.HTTP_201_CREATED, summary="新增登录态")
def create_profile(
    body: LoginProfileIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.mode not in MODES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "mode 仅支持 cookie/token/storage/credentials")
    if body.visibility not in ("private", "team"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "visibility 仅支持 private/team")
    profile = LoginProfile(
        tenant_id=user.tenant_id,
        name=body.name or (body.site or "登录态"),
        site=body.site,
        mode=body.mode,
        status="unknown",
        check_url=body.check_url,
        check_type=body.check_type,
        check_expr=body.check_expr,
        check_interval=body.check_interval,
        owner_id=user.user_id,
        visibility=body.visibility,
    )
    if body.payload:
        store_login_payload(profile, body.payload)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="session.profile.create",
        resource_type="login_profile",
        resource_id=profile.id,
        detail={"site": profile.site, "mode": profile.mode},
        **client_meta(request),
    )
    return profile_out(profile)


@router.get("/profiles/{profile_id}", summary="登录态详情")
def read_profile(
    profile_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    reveal: bool = Query(default=False, description="是否解密返回凭据明文"),
) -> dict[str, Any]:
    profile = get_profile(db, user.tenant_id, profile_id)
    if profile.visibility == "private" and profile.owner_id not in (None, user.user_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权访问该登录态")
    return profile_out(profile, reveal=reveal and profile.owner_id in (None, user.user_id))


@router.patch("/profiles/{profile_id}", summary="更新登录态")
def patch_profile(
    profile_id: str,
    body: LoginProfilePatch,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = get_profile(db, user.tenant_id, profile_id)
    if profile.visibility == "private" and profile.owner_id not in (None, user.user_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权修改该登录态")
    changes = body.model_dump(exclude_none=True)
    payload = changes.pop("payload", None)
    if "mode" in changes and changes["mode"] not in MODES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "mode 非法")
    for field, value in changes.items():
        setattr(profile, field, value)
    if payload is not None:
        store_login_payload(profile, payload)
        profile.status = "unknown"
    profile.updated_at = utcnow()
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="session.profile.update",
        resource_type="login_profile",
        resource_id=profile.id,
        detail={"fields": sorted(body.model_dump(exclude_none=True).keys())},
        **client_meta(request),
    )
    return profile_out(profile)


@router.delete("/profiles/{profile_id}", summary="删除登录态")
def delete_profile(
    profile_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = get_profile(db, user.tenant_id, profile_id)
    if profile.visibility == "private" and profile.owner_id not in (None, user.user_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权删除该登录态")
    db.delete(profile)
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="session.profile.delete",
        resource_type="login_profile",
        resource_id=profile_id,
        **client_meta(request),
    )
    return {"deleted": profile_id}


@router.post("/profiles/{profile_id}/check", summary="检查登录态是否有效")
def check_login_profile(
    profile_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = get_profile(db, user.tenant_id, profile_id)
    result = check_profile(db, profile.id)
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="session.profile.check",
        resource_type="login_profile",
        resource_id=profile.id,
        detail={"status": result.get("status"), "valid": result.get("valid")},
        **client_meta(request),
    )
    return {"profileId": profile.id, **result}


@router.get("/profiles/{profile_id}/events", summary="登录事件历史")
def profile_events(
    profile_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    profile = get_profile(db, user.tenant_id, profile_id)
    rows = db.execute(
        select(LoginEvent)
        .where(LoginEvent.profile_id == profile.id, LoginEvent.tenant_id == user.tenant_id)
        .order_by(LoginEvent.created_at.desc())
        .limit(limit)
    ).scalars().all()
    total = int(
        db.execute(
            select(func.count(LoginEvent.id)).where(
                LoginEvent.profile_id == profile.id, LoginEvent.tenant_id == user.tenant_id
            )
        ).scalar()
        or 0
    )
    return {
        "total": total,
        "items": [
            {
                "id": e.id,
                "runId": e.run_id,
                "status": e.status,
                "detail": e.detail or {},
                "screenshot": e.screenshot,
                "createdAt": e.created_at,
            }
            for e in rows
        ],
    }


# --------------------------------------------------------------------------- #
# 人工接管
# --------------------------------------------------------------------------- #
@router.get("/takeovers", summary="接管会话列表")
def list_takeovers(
    user: CurrentUserDep,
    db: Session = Depends(get_db),
    status_: str | None = Query(default=None, alias="status"),
    run_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    cond = [TakeoverSession.tenant_id == user.tenant_id]
    if status_:
        cond.append(TakeoverSession.status == status_)
    if run_id:
        cond.append(TakeoverSession.run_id == run_id)
    rows = db.execute(
        select(TakeoverSession).where(*cond).order_by(TakeoverSession.created_at.desc()).limit(limit)
    ).scalars().all()
    waiting = int(
        db.execute(
            select(func.count(TakeoverSession.id)).where(
                TakeoverSession.tenant_id == user.tenant_id, TakeoverSession.status == "waiting"
            )
        ).scalar()
        or 0
    )
    return {"waiting": waiting, "items": [takeover_out(t) for t in rows]}


@router.post("/takeovers", status_code=status.HTTP_201_CREATED, summary="发起接管（Worker 暂停等待）")
def create_takeover(
    body: TakeoverIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.reason not in TAKEOVER_REASONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "reason 非法")
    session = TakeoverSession(
        tenant_id=user.tenant_id,
        run_id=body.run_id,
        profile_id=body.profile_id,
        url=body.url,
        reason=body.reason,
        screenshot=body.screenshot,
        status="waiting",
        expires_at=utcnow() + timedelta(seconds=body.ttl_seconds),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="session.takeover.create",
        resource_type="takeover",
        resource_id=session.id,
        detail={"run": session.run_id, "reason": session.reason},
        **client_meta(request),
    )
    return takeover_out(session, with_shot=True)


@router.get("/takeovers/{takeover_id}", summary="接管会话详情")
def read_takeover(
    takeover_id: str,
    user: CurrentUserDep,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    session = get_takeover(db, user.tenant_id, takeover_id)
    return takeover_out(session, with_shot=True)


@router.post("/takeovers/{takeover_id}/claim", summary="认领接管（锁定操作人）")
def claim_takeover(
    takeover_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    session = get_takeover(db, user.tenant_id, takeover_id)
    if session.status == "done" or session.status == "canceled":
        raise HTTPException(status.HTTP_409_CONFLICT, "接管已结束")
    if session.expires_at and session.expires_at < utcnow():
        session.status = "canceled"
        db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, "接管已过期")
    if session.status == "claimed" and session.claimed_by != user.user_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "已被其他用户认领")
    session.status = "claimed"
    session.claimed_by = user.user_id
    session.updated_at = utcnow()
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="session.takeover.claim",
        resource_type="takeover",
        resource_id=session.id,
        **client_meta(request),
    )
    return takeover_out(session, with_shot=True)


@router.post("/takeovers/{takeover_id}/complete", summary="提交接管结果")
def complete_takeover(
    takeover_id: str,
    body: TakeoverResultIn,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    session = get_takeover(db, user.tenant_id, takeover_id)
    if session.status in ("done", "canceled"):
        raise HTTPException(status.HTTP_409_CONFLICT, "接管已结束")
    if session.claimed_by and session.claimed_by != user.user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "接管由其他用户持有")
    result = dict(session.result or {})
    result.update(body.result or {})
    session.result = result
    session.status = "done"
    session.updated_at = utcnow()
    if body.note:
        session.result = {**result, "note": body.note[:500]}
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="session.takeover.complete",
        resource_type="takeover",
        resource_id=session.id,
        detail={"keys": sorted((body.result or {}).keys())},
        **client_meta(request),
    )
    return takeover_out(session, with_shot=True)


@router.post("/takeovers/{takeover_id}/cancel", summary="取消接管")
def cancel_takeover(
    takeover_id: str,
    user: CurrentUserDep,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    session = get_takeover(db, user.tenant_id, takeover_id)
    if session.status == "done":
        raise HTTPException(status.HTTP_409_CONFLICT, "接管已完成")
    session.status = "canceled"
    session.updated_at = utcnow()
    db.commit()
    write_audit(
        db,
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        action="session.takeover.cancel",
        resource_type="takeover",
        resource_id=session.id,
        **client_meta(request),
    )
    return takeover_out(session)


@router.get("/overview", summary="会话概览")
def sessions_overview(user: CurrentUserDep, db: Session = Depends(get_db)) -> dict[str, Any]:
    profiles = db.execute(
        select(LoginProfile.status, func.count(LoginProfile.id))
        .where(LoginProfile.tenant_id == user.tenant_id)
        .group_by(LoginProfile.status)
    ).all()
    waiting = int(
        db.execute(
            select(func.count(TakeoverSession.id)).where(
                TakeoverSession.tenant_id == user.tenant_id,
                TakeoverSession.status.in_(["waiting", "claimed"]),
            )
        ).scalar()
        or 0
    )
    projects = int(
        db.execute(
            select(func.count(Project.id)).where(
                Project.tenant_id == user.tenant_id, Project.deleted_at.is_(None)
            )
        ).scalar()
        or 0
    )
    return {
        "profileStatus": {str(k): int(v) for k, v in profiles},
        "pendingTakeovers": waiting,
        "projects": projects,
        "now": datetime.utcnow(),
    }
