"""Pure helpers for reading a built loop's edge graph. No I/O except loading the kit's loop files."""
from __future__ import annotations

import json
from pathlib import Path

KIT_DIR = Path(__file__).resolve().parents[1]
FAILURE_OPS = frozenset({"is_not_null", "is_not_empty"})


def built_loops() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((KIT_DIR / "loops").glob("*.json"))}


def edge_loops() -> dict[str, dict]:
    """Loops with an edge graph. Phase loops have no edges and are covered by test_loop_refs."""
    return {name: loop["graph"] for name, loop in built_loops().items() if "edges" in loop["graph"]}


def node_ref(node) -> str:
    return node["ref"] if isinstance(node, dict) else node


def action_name(node_id: str) -> str:
    """'action:check_health_url@1' -> 'check_health_url'; other kinds give their bare name too."""
    return node_id.split(":", 1)[-1].split("@", 1)[0]


def outbound(node: str, edges: list[dict]) -> list[dict]:
    return [e for e in edges if e["source"] == node]


def asserts_failure(condition) -> bool:
    """True only when the condition can hold only if the source node set `error`."""
    if not isinstance(condition, dict):
        return False
    if "op" in condition:
        return condition["op"] in FAILURE_OPS and condition.get("field") == "error"
    if "and" in condition:
        return any(asserts_failure(c) for c in condition["and"])
    return "or" in condition and all(asserts_failure(c) for c in condition["or"])


def requires(condition, field: str, value) -> bool:
    """True when every way to satisfy the condition has `field` equal to `value`."""
    if not isinstance(condition, dict):
        return False
    if "and" in condition:
        return any(requires(c, field, value) for c in condition["and"])
    if "or" in condition:
        return all(requires(c, field, value) for c in condition["or"])
    return condition.get("op") == "eq" and condition.get("field") == field and condition.get("value") == value


def reachable(edges: list[dict], entry: str, *, skip=lambda edge: False) -> set[str]:
    seen, frontier = {entry}, [entry]
    while frontier:
        for edge in outbound(frontier.pop(), edges):
            if skip(edge) or edge["target"] in seen:
                continue
            seen.add(edge["target"])
            frontier.append(edge["target"])
    return seen


def clean_reachable(edges: list[dict], entry: str) -> set[str]:
    return reachable(edges, entry, skip=lambda edge: asserts_failure(edge.get("condition")))


def is_sink_shaped(node: str, edges: list[dict]) -> bool:
    """Every outbound edge ends the loop, or hands off to one node that ends it."""
    out = outbound(node, edges)
    return bool(out) and all(e["target"] == "END" or _ends_directly(e["target"], edges) for e in out)


def _ends_directly(node: str, edges: list[dict]) -> bool:
    out = outbound(node, edges)
    return bool(out) and all(e["target"] == "END" for e in out)


def edges_requiring_a_gate(graph: dict) -> list[dict]:
    """All edges except those leaving a non-agent, sink-shaped node in the recovery region."""
    edges, entry = graph["edges"], graph["entry_node"]
    recovery = reachable(edges, entry) - clean_reachable(edges, entry)
    sinks = {n for n in recovery if is_sink_shaped(n, edges) and not n.startswith("agent:")}
    return [e for e in edges if e["source"] not in sinks]


def is_ungated(condition) -> bool:
    """The runtime treats any dict with an "always" key as true, whatever its value."""
    return condition is None or (isinstance(condition, dict) and "always" in condition)


def ungated_offenders(graph: dict) -> list[dict]:
    return [e for e in edges_requiring_a_gate(graph) if is_ungated(e.get("condition"))]
