"""登录态管理：识别登录行为、检查会话、维护与过期检测。"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..models import LoginEvent, LoginProfile
from ..services.secrets import decrypt_text


LOGIN_HINTS = {
    "form": ["<form", "type=\"password\"", "name=\"password\"", "id=\"password\"", "autocomplete=\"current-password\""],
    "captcha": ["captcha", "验证码", "geetest", "recaptcha", "hcaptcha", "slider", "turnstile"],
    "mfa": ["验证码已发送", "two-factor", "2fa", "otp", "authenticator", "短信验证"],
    "success": ["退出登录", "logout", "个人中心", "我的账户", "sign out", "会员中心", "dashboard"],
    "failure": ["用户名或密码错误", "密码错误", "登录失败", "invalid credentials", "incorrect password", "账号或密码"],
    "expired": ["请先登录", "请登录", "登录已过期", "session expired", "未登录", "login required", "401"],
}


def store_login_payload(profile: LoginProfile, payload: dict[str, Any]) -> None:
    from ..services.secrets import encrypt_text

    profile.payload_enc = encrypt_text(json.dumps(payload, ensure_ascii=False))


def load_login_payload(profile: LoginProfile) -> dict[str, Any]:
    raw = decrypt_text(profile.payload_enc)
    try:
        return json.loads(raw) if raw else {}
    except Exception:
        return {}


def detect_login_page(html: str, url: str = "") -> dict[str, Any]:
    """识别登录表单、验证码、成功/失败提示。"""
    low = (html or "").lower()
    hits = {key: [h for h in hints if h.lower() in low] for key, hints in LOGIN_HINTS.items()}
    has_password = any(h in low for h in LOGIN_HINTS["form"])
    score = 0
    if has_password:
        score += 40
    if hits["captcha"]:
        score += 20
    if "login" in (url or "").lower() or "signin" in (url or "").lower():
        score += 30
    if hits["expired"]:
        score += 15
    return {
        "is_login_page": score >= 40,
        "has_password_field": has_password,
        "captcha": hits["captcha"],
        "mfa": hits["mfa"],
        "success_hints": hits["success"],
        "failure_hints": hits["failure"],
        "expired_hints": hits["expired"],
        "score": score,
    }


def check_profile(db: Session, profile_id: str, *, http: Any = None) -> dict[str, Any]:
    profile = db.get(LoginProfile, profile_id)
    if profile is None:
        return {"valid": False, "status": "missing", "detail": {"error": "登录态不存在"}}

    payload = load_login_payload(profile)
    result: dict[str, Any] = {"valid": False, "status": "unknown", "detail": {}}
    if profile.expires_at and profile.expires_at < datetime.utcnow():
        profile.status = "expired"
        db.commit()
        _log(db, profile, "expired", {"reason": "本地记录已过期"})
        return {"valid": False, "status": "expired", "detail": {"reason": "本地记录已过期"}}

    if not profile.check_url:
        profile.status = "unknown"
        db.commit()
        return {"valid": True, "status": "unknown", "detail": {"reason": "未配置检查地址"}}

    client = http
    own_client = False
    if client is None:
        from ..engine.http_engine import HttpClient

        client = HttpClient()
        own_client = True
    try:
        from ..engine.http_engine import apply_login_state

        apply_login_state(client, payload, profile.site)
        res = client.get(profile.check_url, timeout=20)
        detail = {"status": res.status, "url": res.final_url or profile.check_url, "error": res.error}
        text = res.text or ""
        check_type = profile.check_type or "text"
        if check_type == "regex":
            valid = bool(re.search(profile.check_expr, text)) if profile.check_expr else res.ok
        elif check_type == "selector":
            from ..engine.selector import extract_css, extract_xpath

            found = extract_css(text, profile.check_expr) if not profile.check_expr.startswith("/") else extract_xpath(text, profile.check_expr)
            valid = bool(found)
        elif check_type == "status":
            valid = res.status == 200
        else:
            expr = (profile.check_expr or "").strip()
            if expr:
                valid = expr in text
            else:
                valid = res.ok and not detect_login_page(text, res.final_url)["is_login_page"]
        login_info = detect_login_page(text, res.final_url or "")
        detail["loginPage"] = login_info
        if login_info["captcha"]:
            detail["needsHuman"] = True
        result = {"valid": bool(valid), "status": "valid" if valid else "invalid", "detail": detail}
    except Exception as exc:
        result = {"valid": False, "status": "error", "detail": {"error": str(exc)}}
    finally:
        if own_client:
            client.close()

    profile.status = result["status"]
    profile.last_check_at = datetime.utcnow()
    profile.last_check_result = result["detail"]
    if profile.check_interval:
        profile.last_check_at = datetime.utcnow()
    db.commit()
    _log(db, profile, result["status"], result["detail"])
    return result


def _log(db: Session, profile: LoginProfile, status: str, detail: dict, run_id: str | None = None) -> None:
    db.add(
        LoginEvent(
            tenant_id=profile.tenant_id,
            profile_id=profile.id,
            run_id=run_id,
            status=status,
            detail=detail,
        )
    )
    db.commit()


def profiles_due_for_check(db: Session, tenant_id: str) -> list[LoginProfile]:
    now = datetime.utcnow()
    rows = db.query(LoginProfile).filter(LoginProfile.tenant_id == tenant_id).all()
    due = []
    for p in rows:
        if not p.check_interval:
            continue
        if p.last_check_at is None or p.last_check_at + timedelta(seconds=p.check_interval) <= now:
            due.append(p)
    return due
