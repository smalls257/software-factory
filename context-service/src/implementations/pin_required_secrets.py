"""The secret names a pin states it needs, folded into the closure before hashing.

Violation prevented: Black Box. Nothing else tells a worker, before it starts, what the run needs.
"""
from src.core.secret_requirements import closure_secret_requirements


def with_required_secrets(closure: dict, loop_declared=(), loop_label: str = "loop") -> dict:
    """The closure plus the sorted secret names it needs, inside the hash so a pin states its
    needs the same way it states its versions (Black Box: nothing else tells a worker up front)."""
    needed = closure_secret_requirements(closure, loop_declared, loop_label)
    return {**closure, "required_secrets": needed}


def _declared_by_loop(loop_version: dict) -> list:
    graph = loop_version.get("graph")
    declared = graph.get("required_secrets") if isinstance(graph, dict) else None
    return declared if isinstance(declared, list) else []


def _loop_label(loop_version: dict) -> str:
    return f"loop:{loop_version.get('name')}@{loop_version.get('version')}"


def with_loop_required_secrets(closure: dict, loop_version: dict) -> dict:
    return with_required_secrets(closure, _declared_by_loop(loop_version), _loop_label(loop_version))
