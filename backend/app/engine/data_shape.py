"""JSON input discovery and explicitly defined record shapes."""
from __future__ import annotations

import json
import hashlib
import re
from copy import deepcopy
from typing import Any

from .runtime import Runtime, resolve
from .selector import json_child_path, json_get, json_matches, json_path_tokens

MISSING = object()


def record_selected(record: Any, index: int, rule: dict[str, Any] | None) -> bool:
    """A user selection is a real extraction filter, not merely a preview highlight."""
    if rule is None:
        return True
    if not isinstance(rule, dict):
        raise ValueError("记录筛选必须是对象")
    if "indexes" in rule:
        if not isinstance(rule["indexes"], list):
            raise ValueError("记录索引必须是数组")
        return index in rule["indexes"]
    path = rule.get("path")
    values = rule.get("values")
    if not isinstance(path, str) or not isinstance(values, list):
        raise ValueError("记录筛选需要 path 和 values 数组")
    value = json_get(record, path, MISSING)
    if value is MISSING:
        return False
    return any(value == candidate and (not isinstance(value, bool) and not isinstance(candidate, bool) or type(value) is type(candidate)) for candidate in values)


def read_json_source(rt: Runtime, config: dict[str, Any]) -> Any:
    explicit = "source" in config and config["source"] != ""
    if explicit:
        source = resolve(config["source"], rt)
    else:
        source = rt.input
        if isinstance(source, dict) and "json" in source and source["json"] is not None:
            return deepcopy(source["json"])
        if isinstance(source, dict) and "body" in source:
            source = source["body"]
            if isinstance(source, str):
                try:
                    return json.loads(source)
                except json.JSONDecodeError as exc:
                    raise ValueError("上游响应正文不是有效 JSON，请检查响应内容或指定数据来源") from exc
        if not rt.previous and source == {}:
            if "json" in rt.vars:
                source = rt.vars["json"]
            elif rt.json_data is not None:
                source = rt.json_data
            else:
                raise ValueError("没有可识别的上游 JSON，请连接 HTTP/API 节点并先读取上游结果")
    if isinstance(source, str):
        try:
            source = json.loads(source)
        except json.JSONDecodeError:
            pass  # An explicitly selected JSON string value is also a valid scalar.
    return deepcopy(source)


def cast_value(value: Any, type_: str) -> Any:
    if type_ in ("", "auto") or value is None:
        return value
    if type_ == "string":
        return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list, bool)) else str(value)
    if type_ == "number":
        return float(value)
    if type_ == "integer":
        number = float(value)
        if not number.is_integer():
            raise ValueError(f"{value!r} 不是整数")
        return int(number)
    if type_ == "boolean":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1", "yes", "是"):
            return True
        if str(value).lower() in ("false", "0", "no", "否"):
            return False
        raise ValueError(f"{value!r} 不能转换为布尔值")
    if type_ in ("object", "array"):
        parsed = json.loads(value) if isinstance(value, str) else value
        if not isinstance(parsed, dict if type_ == "object" else list):
            raise ValueError(f"字段不是 {type_} 类型")
        return parsed
    raise ValueError(f"未知字段类型: {type_}")


def map_record(record: Any, fields: list[dict[str, Any]], source_key: str | int | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for field in fields:
        name = str(field.get("name") or "").strip()
        if not name:
            raise ValueError("格式字段名称不能为空")
        parts = json_path_tokens(name)
        if not parts or any(part is None or part in ("__proto__", "constructor", "prototype") for part in parts):
            raise ValueError(f"字段名称不合法: {name}")
        parts = [str(part) for part in parts]
        path = field.get("path") or field.get("source") or name
        value = source_key if path == "$key" else record if path == "$value" else json_get(record, path, MISSING)
        if value is MISSING:
            if "default" in field:
                value = field["default"]
            elif field.get("required"):
                raise ValueError(f"必需字段 {name} 的来源路径不存在: {path}")
            else:
                value = None
        value = cast_value(deepcopy(value), field.get("type") or "auto")
        target = result
        for part in parts[:-1]:
            if part in target and not isinstance(target[part], dict):
                raise ValueError(f"字段路径冲突: {name}")
            target = target.setdefault(part, {})
        if parts[-1] in target:
            raise ValueError(f"字段名称重复或路径冲突: {name}")
        target[parts[-1]] = value
    return result


def discover_json_lists(data: Any) -> list[dict[str, Any]]:
    """Find arrays and ID-keyed object collections; normalize dynamic ID layers to * paths."""
    paths: dict[str, str] = {}

    def visit(value: Any, path: str, depth: int) -> None:
        if depth > 9 or len(paths) >= 60:
            return
        if isinstance(value, list):
            paths[path] = "array"
            for item in value[:2]:
                if isinstance(item, (dict, list)):
                    visit(item, f"{path}[*]", depth + 1)
        elif isinstance(value, dict) and value:
            keys = list(value)
            object_values = all(isinstance(item, dict) for item in value.values())
            collection_values = all(isinstance(item, (dict, list)) for item in value.values())
            id_keys = all(re.fullmatch(r"(?:[A-Za-z_\-]*\d+|[a-fA-F0-9\-]{16,})", str(key)) for key in keys)
            uniform = len(keys) > 1 and object_values and len({tuple(sorted(item.keys())) for item in value.values()}) == 1 and not any(isinstance(child, list) for item in value.values() for child in item.values())
            if collection_values and (id_keys or uniform):
                paths[f"{path}.*"] = "id-map"
                for item in list(value.values())[:3]:
                    visit(item, f"{path}.*", depth + 1)
            else:
                for key, child in list(value.items())[:80]:
                    visit(child, json_child_path(path, str(key)), depth + 1)

    visit(data, "$", 0)
    candidates = []
    for path, kind in paths.items():
        matches = json_matches(data, path)
        rows = [(item, key if key is not None else index) for value, key in matches for index, item in enumerate(value if isinstance(value, list) else [value])]
        sample = rows[0][0] if rows else None
        label = path.split(".")[-1].replace("[*]", "") or "list"
        if label == "*":
            label = path.split(".")[-2] if "." in path else "list"
        candidate_id = re.sub(r"\W+", "_", label).strip("_") or "list"
        candidate_id += "_" + hashlib.sha1(path.encode()).hexdigest()[:6]
        candidates.append({"id": candidate_id, "path": path, "kind": kind, "count": len(rows),
                           "sample": sample, "keys": [key for _, key in rows[:5]],
                           "fields": list(sample) if isinstance(sample, dict) else ["value"]})
    candidates.sort(key=lambda item: (
        -(40 if item["kind"] == "array" else 0) - (20 if re.search(r"(?:items|list|rows|records|results|products|users)$", item["path"], re.I) else 0)
        - (10 if isinstance(item["sample"], dict) else 0) - (5 if item["count"] else 0), len(item["path"]), item["path"],
    ))
    return candidates


def storage_records(rt: Runtime, config: dict[str, Any]) -> list[dict[str, Any]]:
    if "source" not in config and not rt.ctx.items and rt.input == {} and not rt.previous:
        return []
    if "source" in config and config["source"] != "":
        source = resolve(config["source"], rt)
    elif isinstance(rt.input, dict) and isinstance(rt.input.get("items"), list):
        source = rt.input["items"]
    elif rt.ctx.items:
        source = rt.ctx.items
    elif isinstance(rt.input, dict):
        source = next((rt.input[key] for key in ("items", "data", "json", "body") if key in rt.input and rt.input[key] is not None), rt.input)
    else:
        source = rt.input
    if isinstance(source, str):
        try:
            source = json.loads(source)
        except json.JSONDecodeError:
            pass
    rows = source if isinstance(source, list) else [source]
    fields = config.get("fields")
    if fields is not None and (not isinstance(fields, list) or not fields):
        raise ValueError("请至少定义一个保存字段，或选择原样保存")
    template = config.get("format")
    if template is not None and (not isinstance(template, dict) or not template):
        raise ValueError("保存格式模板必须是非空 JSON 对象")
    result = []
    for index, row in enumerate(rows):
        if not record_selected(row, index, config.get("filter")):
            continue
        if template is not None:
            previous_record = rt.record
            try:
                rt.record = row
                shaped = resolve(template, rt)
            finally:
                rt.record = previous_record
        elif fields is not None:
            shaped = map_record(row, fields)
        else:
            shaped = deepcopy(row) if isinstance(row, dict) else {"value": row}
        result.append(shaped)
    return result
