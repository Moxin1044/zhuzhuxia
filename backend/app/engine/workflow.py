"""工作流执行器：节点图遍历、条件分支、循环回边、断点、取消。"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from copy import deepcopy
from datetime import datetime
from typing import Any

from .context import RunCanceled, RunContext
from .nodes import REGISTRY, execute_node
from .runtime import Runtime


class GraphError(ValueError):
    pass


def validate_graph(graph: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(graph, dict):
        return ["工作流必须是对象"]
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return ["nodes 和 edges 必须是数组"]
    if not nodes:
        errors.append("工作流为空，至少需要一个节点")
        return errors
    ids: set[str] = set()
    for n in nodes:
        if not isinstance(n, dict):
            errors.append("节点必须是对象")
            continue
        node_id = n.get("id")
        if not isinstance(node_id, str) or not node_id.strip():
            errors.append("节点 ID 必须是非空字符串")
        elif node_id in ids:
            errors.append(f"节点 ID 重复: {node_id}")
        else:
            ids.add(node_id)
        if not isinstance(n.get("config", {}), dict):
            errors.append(f"节点 {node_id} 配置必须是对象")
        if not isinstance(n.get("type"), str):
            errors.append(f"节点 {node_id} 类型必须是字符串")
            continue
        if n.get("type") not in REGISTRY:
            errors.append(f"节点 {n.get('id')} 类型未知: {n.get('type')}")
    for e in edges:
        if not isinstance(e, dict):
            errors.append("连线必须是对象")
            continue
        if not isinstance(e.get("source"), str) or e.get("source") not in ids:
            errors.append(f"连线起点不存在: {e.get('source')}")
        if not isinstance(e.get("target"), str) or e.get("target") not in ids:
            errors.append(f"连线终点不存在: {e.get('target')}")
    if not errors:
        starts = [n for n in nodes if n.get("type") == "flow.start"]
        if len(starts) > 1:
            errors.append("工作流只能有一个开始节点")
        reachable: set[str] = set()
        pending = list(_start_nodes(nodes, edges))
        adjacency: dict[str, list[str]] = defaultdict(list)
        for edge in edges:
            adjacency[edge["source"]].append(edge["target"])
        while pending:
            current = pending.pop()
            if current in reachable:
                continue
            reachable.add(current)
            pending.extend(adjacency[current])
        for node_id in sorted(ids - reachable):
            errors.append(f"节点无法从执行入口到达: {node_id}")
    return errors


def _start_nodes(nodes: list[dict], edges: list[dict]) -> list[str]:
    targets = {e.get("target") for e in edges}
    roots = [n["id"] for n in nodes if n["id"] not in targets]
    if not roots:
        starts = [n["id"] for n in nodes if n.get("type") == "flow.start"]
        return starts[:1] or [nodes[0]["id"]]
    # 优先 flow.start
    for rid in roots:
        node = next(n for n in nodes if n["id"] == rid)
        if node.get("type") == "flow.start":
            return [rid]
    return [roots[0]]


def upstream_graph(graph: dict[str, Any], target_node: dict[str, Any]) -> dict[str, Any]:
    """截取真正位于目标节点之前的路径，目标的出边被移除，分页回边不会拖入后续节点。"""
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list) or not isinstance(graph.get("edges", []), list):
        raise GraphError("调试工作流结构不合法")
    nodes = graph["nodes"]
    edges = graph.get("edges") or []
    errors = [error for error in validate_graph(graph) if not error.startswith("节点无法从执行入口到达:")]
    if errors:
        raise GraphError("; ".join(errors))
    target_id = target_node.get("id")
    if not target_id or not any(node.get("id") == target_id for node in nodes):
        raise GraphError("调试节点不在当前工作流中，请先添加并连接该节点")
    # Validate structural errors, but unrelated unconnected draft nodes do not block a preview.
    cut_edges = [edge for edge in edges if edge["source"] != target_id]
    reachable: set[str] = set()
    pending = _start_nodes(nodes, edges)
    while pending:
        current = pending.pop()
        if current in reachable:
            continue
        reachable.add(current)
        pending.extend(edge["target"] for edge in cut_edges if edge["source"] == current)
    if target_id not in reachable:
        raise GraphError("当前节点未连接到工作流入口，无法取得上游数据；请先连接节点")
    ancestors: set[str] = set()
    pending = [target_id]
    while pending:
        current = pending.pop()
        if current in ancestors:
            continue
        ancestors.add(current)
        pending.extend(edge["source"] for edge in cut_edges if edge["target"] == current)
    included = reachable & ancestors
    return {
        "nodes": [target_node if node["id"] == target_id else node for node in nodes if node["id"] in included],
        "edges": [edge for edge in cut_edges if edge["source"] in included and edge["target"] in included],
    }


def run_graph(rt: Runtime, graph: dict[str, Any], *, max_steps: int = 5000, stop_at: str | None = None, stop_before: str | None = None) -> dict[str, Any]:
    ctx = rt.ctx
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    errors = validate_graph(graph)
    if errors:
        raise GraphError("; ".join(errors))

    by_id = {n["id"]: n for n in nodes}
    outgoing: dict[str, list[dict]] = defaultdict(list)
    for e in edges:
        outgoing[e.get("source")].append(e)

    # 每条待执行路径携带自己的来源结果，避免分支间串用最近执行节点的数据。
    queue = deque((node_id, None, {}) for node_id in _start_nodes(nodes, edges))
    visits: dict[str, int] = defaultdict(int)
    steps = 0
    last_save = time.monotonic()
    node_reports: list[dict[str, Any]] = []
    stopped_before = None

    while queue:
        node_id, source_id, source_result = queue.popleft()
        node = by_id.get(node_id)
        if node is None:
            continue
        steps += 1
        if steps > max_steps:
            raise GraphError(f"执行步数超过上限 {max_steps}，终止")
        ctx.check_cancel()
        rt.input = deepcopy(source_result.get("output", {}))
        rt.previous = {"id": source_id, **deepcopy(source_result)} if source_id else {}
        if node_id == stop_before:
            stopped_before = node_id
            break

        visits[node_id] += 1
        spec = REGISTRY.get(node.get("type"))
        limit = (spec.max_loops if spec and spec.max_loops else 0) or 200
        if visits[node_id] > limit:
            ctx.mark(node_id, "error")
            raise GraphError(f"节点 {node_id} 循环超过 {limit} 次，终止")

        ctx.mark(node_id, "running")
        node_started = time.monotonic()
        error_recorded = False
        try:
            result = execute_node(node, rt) or {}
            if "output" not in result:
                result = {**result, "output": deepcopy(rt.input)}
            status = result.get("status", "success")
        except RunCanceled:
            raise
        except Exception as exc:
            ctx.mark(node_id, "error")
            ctx.record_error(node_id, exc)
            error_recorded = True
            if node.get("config", {}).get("continue_on_error"):
                result, status = {"message": str(exc)}, "error"
            else:
                raise

        elapsed = int((time.monotonic() - node_started) * 1000)
        stored_result = deepcopy(result)
        rt.node_outputs[node_id] = stored_result
        if status in ("error", "timeout") and not error_recorded:
            ctx.stats["errors"] += 1
        ctx.mark(node_id, "success" if status not in ("error", "timeout") else status)
        node_reports.append(
            {
                "nodeId": node_id,
                "type": node.get("type"),
                "status": status,
                "ms": elapsed,
                "message": str(result.get("message", ""))[:300],
            }
        )
        ctx.run.logs = {"events": ctx.logs[-200:], "nodes": node_reports[-100:]}
        if node_id == stop_at:
            break

        for edge in outgoing.get(node_id, []):
            handle = edge.get("sourceHandle") or edge.get("source_handle") or ""
            if handle and status and handle not in ("", status):
                # 分支边：仅当 handle 与节点返回状态一致
                if handle.lower() != str(status).lower():
                    continue
            cond = edge.get("condition")
            if cond and edge.get("loop") is not True:
                from .nodes import _safe_bool

                if not _safe_bool(str(cond), rt):
                    continue
            target = edge.get("target")
            if target:
                queue.append((target, node_id, stored_result))

        if time.monotonic() - last_save > 2.0:
            ctx.save_checkpoint(rt.snapshot())
            last_save = time.monotonic()

    ctx.check_cancel()
    ctx.save_checkpoint(rt.snapshot())
    summary = ctx.snapshot_stats()
    summary["nodeReports"] = node_reports
    summary["steps"] = steps
    if stopped_before:
        summary["stoppedBefore"] = stopped_before
    summary["finishedAt"] = datetime.utcnow().isoformat(timespec="seconds")
    return summary
