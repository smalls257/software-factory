"""One structural rule set for a Loop's authored graph, shared by publish and validate.

Violation prevented: Distributed Monolith. Publish used to check grammar only, so a
loop with a dangling edge or an unreachable node published fine and was rejected
later by the worker (factory/pipeline/graph.py). Context-service cannot import
factory/, so this module restates those checks once, purely, and
factory/tests/test_pipeline_graph.py-style parity tests keep the two honest.
"""
from __future__ import annotations

from collections import deque

from .phase_routes import UnroutablePhase, phase_edges
from .pin_resolver import MalformedGraph, top_level_refs

END = "END"


def validate_structure(graph) -> None:
    """Raise MalformedGraph naming the first structural fault; return None when sound.

    Expects a graph that already passed `validate_graph_shape`. A graph that names
    no nodes has nothing to walk, so it is left to the other publish gates.
    """
    nodes = _node_refs(graph)
    if not nodes:
        return
    edges = _edges(graph)
    _reject_duplicate_ids(nodes)
    entry = _entry_of(graph, nodes)
    _reject_dangling_edges(nodes, edges)
    _reject_nodes_without_outbound(nodes, edges)
    _reject_unreachable(nodes, edges, entry)
    _reject_success_without_error_route(edges)


def count_nodes(graph) -> int:
    return len(_node_refs(graph))


def _node_refs(graph) -> list[str]:
    return top_level_refs(graph) if isinstance(graph, dict) else []


def _edges(graph: dict) -> list[tuple[str, str, dict | None]]:
    try:
        raw = phase_edges(graph["phases"]) if "phases" in graph else graph.get("edges", [])
    except UnroutablePhase as exc:
        raise MalformedGraph(str(exc)) from exc
    return [_edge_triple(edge) for edge in raw]


def _edge_triple(edge) -> tuple[str, str, dict | None]:
    if isinstance(edge, dict):
        return edge.get("source"), edge.get("target"), edge.get("condition")
    return edge[0], edge[1], None


def _bare_name(ref: str) -> str:
    return ref.split(":", 1)[-1].split("@", 1)[0]


def _entry_of(graph: dict, nodes: list[str]) -> str:
    declared = graph.get("entry_node")
    if declared is None:
        return nodes[0]
    matches = [n for n in nodes if n == declared or _bare_name(n) == declared]
    if not matches:
        raise MalformedGraph(f"entry node '{declared}' is not a declared node")
    return matches[0]


def _reject_duplicate_ids(nodes: list[str]) -> None:
    seen: set[str] = set()
    for ref in nodes:
        if ref in seen:
            raise MalformedGraph(f"duplicate node id '{ref}'")
        seen.add(ref)


def _reject_dangling_edges(nodes: list[str], edges: list) -> None:
    declared = set(nodes)
    for source, target, _ in edges:
        if source not in declared:
            raise MalformedGraph(f"edge source '{source}' is not a declared node")
        if target != END and target not in declared:
            raise MalformedGraph(f"edge target '{target}' is not a declared node")


def _reject_nodes_without_outbound(nodes: list[str], edges: list) -> None:
    sources = {source for source, _, _ in edges}
    for ref in nodes:
        if ref not in sources:
            raise MalformedGraph(f"node '{ref}' has no outbound edge; add an edge to {END}")


def _reject_unreachable(nodes: list[str], edges: list, entry: str) -> None:
    reached = _reachable(entry, edges)
    orphans = [ref for ref in nodes if ref not in reached]
    if orphans:
        raise MalformedGraph(f"nodes unreachable from entry '{entry}': {', '.join(orphans)}")


def _reachable(entry: str, edges: list) -> set[str]:
    targets: dict[str, list[str]] = {}
    for source, target, _ in edges:
        targets.setdefault(source, []).append(target)
    seen: set[str] = set()
    queue = deque([entry])
    while queue:
        node = queue.popleft()
        if node in seen or node == END:
            continue
        seen.add(node)
        queue.extend(targets.get(node, []))
    return seen


def _reject_success_without_error_route(edges: list) -> None:
    for source in {s for s, _, _ in edges}:
        outgoing = [cond for s, _, cond in edges if s == source]
        if any(_is_success_route(c) for c in outgoing) and not any(_is_error_route(c) for c in outgoing):
            raise MalformedGraph(
                f"node '{source}' routes on success but has no error route; "
                "add an edge on error is_not_null or an unconditional edge"
            )


def _error_ops(condition) -> set[str]:
    if not isinstance(condition, dict):
        return set()
    nested = [c for key in ("and", "or") for c in condition.get(key, [])]
    own = {condition["op"]} if condition.get("field") == "error" and "op" in condition else set()
    return own.union(*(_error_ops(c) for c in nested)) if nested else own


def _is_success_route(condition) -> bool:
    return "is_null" in _error_ops(condition)


def _is_error_route(condition) -> bool:
    unconditional = not condition or condition.get("always") is True
    return unconditional or "is_not_null" in _error_ops(condition)
