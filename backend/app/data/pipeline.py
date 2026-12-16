"""数据管线：字段映射、清洗、校验、去重、增量更新、版本、存储。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any, Iterable

from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..engine.pagination import content_hash
from ..models import Record, RecordRevision


# --------------------------------------------------------------------------- #
# 清洗
# --------------------------------------------------------------------------- #
def _to_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def clean_value(value: Any, rules: dict[str, Any] | None = None) -> Any:
    """按规则清洗单值。rules: {trim, collapse_ws, strip_html, regex:[{pattern,repl}], date_format:{input, output}, cast, default, max_length, lowercase}"""
    rules = rules or {}
    if value is None or value == "":
        value = rules.get("default", "")
    if rules.get("strip_html") and isinstance(value, str):
        value = BeautifulSoup(value, "lxml").get_text(" ", strip=True)
    if isinstance(value, str) and rules.get("trim", True):
        value = value.strip()
    if isinstance(value, str) and rules.get("collapse_ws"):
        value = re.sub(r"\s+", " ", value)
    for item in rules.get("regex", []) or []:
        pattern = item.get("pattern")
        repl = item.get("repl", "")
        if pattern and isinstance(value, str):
            try:
                value = re.sub(pattern, repl, value, flags=item.get("flags", 0))
            except re.error:
                pass
    if isinstance(value, str) and rules.get("lowercase"):
        value = value.lower()
    cast = rules.get("cast")
    if cast and value not in ("", None):
        try:
            if cast == "int":
                value = int(float(re.sub(r"[^\d.\-]", "", _to_str(value)) or 0))
            elif cast == "float":
                value = float(re.sub(r"[^\d.\-]", "", _to_str(value)) or 0)
            elif cast == "bool":
                value = _to_str(value).lower() in ("1", "true", "yes", "y", "是")
            elif cast == "str":
                value = _to_str(value)
        except (ValueError, TypeError):
            value = rules.get("cast_default", None)
    if isinstance(value, str) and rules.get("max_length"):
        value = value[: int(rules["max_length"])]
    date_rule = rules.get("date_format")
    if date_rule and isinstance(value, str) and value:
        value = format_date(value, date_rule.get("input"), date_rule.get("output", "%Y-%m-%d %H:%M:%S"))
    prefix = rules.get("prefix")
    suffix = rules.get("suffix")
    if value not in (None, "") and (prefix or suffix):
        value = f"{prefix or ''}{value}{suffix or ''}"
    return value


def format_date(value: str, input_fmt: str | None, output_fmt: str) -> str:
    formats = [input_fmt] if input_fmt else [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d",
        "%Y年%m月%d日",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S.%f%z",
    ]
    raw = value.strip()
    for fmt in formats:
        if not fmt:
            continue
        try:
            dt = datetime.strptime(raw, fmt)
            return dt.strftime(output_fmt)
        except ValueError:
            continue
    # 时间戳
    if re.fullmatch(r"\d{10}|\d{13}", raw):
        ts = int(raw)
        if len(raw) == 13:
            ts //= 1000
        try:
            return datetime.fromtimestamp(ts).strftime(output_fmt)
        except (ValueError, OSError):
            return value
    return value


def apply_mapping(item: dict[str, Any], mapping: list[dict[str, Any]] | None) -> dict[str, Any]:
    """原始字段 → 标准字段。mapping: [{source, target, rules}]"""
    if not mapping:
        return dict(item)
    out: dict[str, Any] = {}
    for rule in mapping:
        target = rule.get("target") or rule.get("source")
        source = rule.get("source") or target
        value = item
        for part in str(source).split("."):
            if isinstance(value, dict):
                value = value.get(part)
            else:
                value = None
                break
        out[str(target)] = clean_value(value, rule.get("rules"))
    return out


# --------------------------------------------------------------------------- #
# 校验
# --------------------------------------------------------------------------- #
def validate_item(item: dict[str, Any], schema: list[dict[str, Any]] | None) -> tuple[bool, list[str]]:
    """schema: [{field, required, type, min, max, pattern, enum, max_length}]"""
    errors: list[str] = []
    for rule in schema or []:
        field = rule.get("field")
        if not field:
            continue
        value = item.get(field)
        empty = value is None or value == "" or value == []
        if rule.get("required") and empty:
            errors.append(f"{field} 必填")
            continue
        if empty:
            continue
        ftype = rule.get("type")
        if ftype == "int" and not isinstance(value, int):
            try:
                int(value)
            except (TypeError, ValueError):
                errors.append(f"{field} 应为整数")
        elif ftype == "float" and not isinstance(value, (int, float)):
            try:
                float(value)
            except (TypeError, ValueError):
                errors.append(f"{field} 应为数字")
        elif ftype == "url" and isinstance(value, str) and not re.match(r"^https?://", value):
            errors.append(f"{field} 不是合法 URL")
        elif ftype == "email" and isinstance(value, str) and "@" not in value:
            errors.append(f"{field} 不是合法邮箱")
        if isinstance(value, str):
            if rule.get("min") and len(value) < int(rule["min"]):
                errors.append(f"{field} 长度小于 {rule['min']}")
            if rule.get("max") and len(value) > int(rule["max"]):
                errors.append(f"{field} 长度大于 {rule['max']}")
            if rule.get("max_length") and len(value) > int(rule["max_length"]):
                errors.append(f"{field} 超过最大长度")
            if rule.get("pattern") and not re.search(rule["pattern"], value):
                errors.append(f"{field} 不匹配 {rule['pattern']}")
        if rule.get("enum") and value not in rule["enum"]:
            errors.append(f"{field} 不在允许值内")
    return (len(errors) == 0, errors)


# --------------------------------------------------------------------------- #
# 去重 / 主键
# --------------------------------------------------------------------------- #
def compute_unique_key(item: dict[str, Any], key_fields: list[str] | None, fallback_hash: bool = True) -> str:
    if key_fields:
        parts = [_to_str(item.get(f)) for f in key_fields]
        if any(p.strip() for p in parts):
            return "|".join(parts)
    if fallback_hash:
        return content_hash(json.dumps(item, ensure_ascii=False, sort_keys=True))[:32]
    return ""


def dedupe_items(items: Iterable[dict[str, Any]], key_fields: list[str] | None) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in items:
        key = compute_unique_key(item, key_fields)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


# --------------------------------------------------------------------------- #
# 存储（增量）
# --------------------------------------------------------------------------- #
def store_items(
    db: Session,
    *,
    tenant_id: str,
    project_id: str,
    task_id: str | None,
    run_id: str | None,
    items: list[dict[str, Any]],
    source_url: str = "",
    policy: dict[str, Any] | None = None,
    task_version: int = 1,
) -> dict[str, int]:
    """增量写入：created/updated/unchanged/skipped/errors。"""
    policy = policy or {}
    key_fields = policy.get("unique_fields") or []
    schema = policy.get("schema") or []
    mapping = policy.get("mapping") or []
    strict = policy.get("strict", False)
    keep_history = policy.get("keep_history", True)
    stats = {"created": 0, "updated": 0, "unchanged": 0, "skipped": 0, "errors": 0}

    for raw in items:
        mapped = apply_mapping(raw, mapping)
        ok, errors = validate_item(mapped, schema)
        if not ok:
            stats["errors"] += 1
            if strict:
                continue
            mapped["_validation_errors"] = errors

        key = compute_unique_key(mapped, key_fields)
        if not key:
            stats["skipped"] += 1
            continue
        digest = content_hash(json.dumps(mapped, ensure_ascii=False, sort_keys=True))

        existing = db.execute(
            select(Record).where(
                Record.tenant_id == tenant_id,
                Record.project_id == project_id,
                Record.unique_key == key,
                Record.is_current.is_(True),
            )
        ).scalars().first()

        if existing is None:
            rec = Record(
                tenant_id=tenant_id,
                project_id=project_id,
                task_id=task_id,
                run_id=run_id,
                source_url=source_url,
                content_hash=digest,
                unique_key=key,
                data=mapped,
                version=1,
                change_type="created",
            )
            db.add(rec)
            db.flush()
            if keep_history:
                db.add(
                    RecordRevision(
                        tenant_id=tenant_id,
                        record_id=rec.id,
                        run_id=run_id,
                        version=1,
                        data=mapped,
                        content_hash=digest,
                        change_type="created",
                        source_url=source_url,
                        task_version=task_version,
                    )
                )
            stats["created"] += 1
        elif existing.content_hash == digest:
            stats["unchanged"] += 1
            existing.collected_at = datetime.utcnow()
        else:
            existing.data = mapped
            existing.content_hash = digest
            existing.version += 1
            existing.change_type = "updated"
            existing.collected_at = datetime.utcnow()
            existing.run_id = run_id
            existing.source_url = source_url or existing.source_url
            if keep_history:
                db.add(
                    RecordRevision(
                        tenant_id=tenant_id,
                        record_id=existing.id,
                        run_id=run_id,
                        version=existing.version,
                        data=mapped,
                        content_hash=digest,
                        change_type="updated",
                        source_url=source_url,
                        task_version=task_version,
                    )
                )
            stats["updated"] += 1
        db.commit()
    return stats


def purge_records(
    db: Session,
    *,
    tenant_id: str,
    project_id: str,
    older_than_days: int | None = None,
    archive: bool = True,
) -> int:
    from datetime import timedelta

    q = select(Record).where(Record.tenant_id == tenant_id, Record.project_id == project_id)
    if older_than_days:
        q = q.where(Record.collected_at < datetime.utcnow() - timedelta(days=older_than_days))
    rows = db.execute(q).scalars().all()
    for rec in rows:
        if archive:
            db.add(
                RecordRevision(
                    tenant_id=rec.tenant_id,
                    record_id=rec.id,
                    run_id=rec.run_id,
                    version=rec.version,
                    data=rec.data,
                    content_hash=rec.content_hash,
                    change_type="archived",
                    source_url=rec.source_url,
                )
            )
        db.delete(rec)
    db.commit()
    return len(rows)
