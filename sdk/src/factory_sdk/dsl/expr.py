"""AST builders for the scripted gate. Each builder returns a dict-shaped
ExprNode; gate.scripted(expr.<...>()) wraps the root in the scripted gate
shape. Mirrors the C# ExprParser; identical validation rules so in-repo
authors fail fast at template construct time.
"""

from __future__ import annotations

from typing import Any


def signal_count(
    *,
    name: str,
    success: bool | None = None,
    min: int | None = None,
    max: int | None = None,
) -> dict[str, Any]:
    """Count phase signals matching name (+ optional success filter); compare
    to min/max. At least one of min/max must be set.
    """
    if min is None and max is None:
        raise ValueError("signal_count requires at least one of min or max")
    if min is not None and min < 0:
        raise ValueError(f"signal_count: min={min} must be >= 0")
    if max is not None and max < 0:
        raise ValueError(f"signal_count: max={max} must be >= 0")
    if min is not None and max is not None and max < min:
        raise ValueError(f"signal_count: max={max} < min={min}")

    out: dict[str, Any] = {"op": "signal_count", "name": name}
    if success is not None:
        out["success"] = success
    if min is not None:
        out["min"] = min
    if max is not None:
        out["max"] = max
    return out


def gate(name: str) -> dict[str, Any]:
    """Delegate to a named IGateEvaluator at evaluation time."""
    if not name:
        raise ValueError("gate: name must be non-empty")
    if name == "scripted":
        raise ValueError(
            "gate cannot reference 'scripted' (recursion guard)")
    return {"op": "gate", "name": name}


def all_of(*nodes: dict[str, Any]) -> dict[str, Any]:
    """All children must be Done; any Failed wins."""
    if not nodes:
        raise ValueError("all_of requires at least one arg")
    return {"op": "all", "args": list(nodes)}


def any_of(*nodes: dict[str, Any]) -> dict[str, Any]:
    """At least one child must be Done; any Failed wins."""
    if not nodes:
        raise ValueError("any_of requires at least one arg")
    return {"op": "any", "args": list(nodes)}
