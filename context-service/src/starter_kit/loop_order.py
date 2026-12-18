"""Publish order for kit loops: a loop's children must exist before it does."""

from __future__ import annotations

from graphlib import CycleError, TopologicalSorter


def order_loops_by_dependency(loops: list) -> list:
    """`loops` are objects with `.name` and `.definition`. Children come first."""
    by_name = {loop.name: loop for loop in loops}
    graph = {name: _child_names(loop, by_name) for name, loop in by_name.items()}
    try:
        return [by_name[name] for name in TopologicalSorter(graph).static_order()]
    except CycleError as exc:
        raise ValueError(f"loop dependency cycle: {exc.args[1]}") from exc


def child_loop_names(loop) -> set[str]:
    return {_loop_name(ref) for ref in _loop_refs(loop.definition.get("graph") or {})}


def _child_names(loop, known: dict) -> set[str]:
    children = child_loop_names(loop)
    unknown = sorted(children - known.keys())
    if unknown:
        raise ValueError(f"loop {loop.name} references loops not in the kit: {', '.join(unknown)}")
    return children


def _loop_refs(graph: dict) -> list[str]:
    node_refs = [node["ref"] if isinstance(node, dict) else node for node in graph.get("nodes", [])]
    phase_refs = [life["ref"] for phase in graph.get("phases", []) for life in phase.get("lifecycles", [])]
    return [ref for ref in node_refs + phase_refs if ref.startswith("loop:")]


def _loop_name(ref: str) -> str:
    return ref.removeprefix("loop:").split("@", 1)[0]
