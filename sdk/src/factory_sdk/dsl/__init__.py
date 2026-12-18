"""factory_sdk.dsl — the dependency-light half of factory_sdk.

`@loop` authoring, phase builders, validation. Produces dicts. No httpx, no
Temporal, no Redis, no asyncpg — enforced by sdk/tests/dsl/test_no_runtime_dependencies.py.
HTTP/CLI/publish live one level up in factory_sdk (client.py, publish.py,
cli.py, loader.py) — the loader/runner half.
"""

from . import expr, phase_names, phase_signals
from .loop import (
    ALWAYS,
    EXECUTION_MODES,
    LoopDefinition,
    Predicate,
    action,
    agent,
    all_of,
    any_of,
    build_graph,
    gate,
    loop,
    loop_ref,
    when,
    when_field,
)
from .phase import SlotBuilder, convergence, phase, slot
from .phase import gate as phase_gate

__all__ = [
    "ALWAYS",
    "EXECUTION_MODES",
    "LoopDefinition",
    "Predicate",
    "SlotBuilder",
    "action",
    "agent",
    "all_of",
    "any_of",
    "build_graph",
    "convergence",
    "expr",
    "gate",
    "loop",
    "loop_ref",
    "phase",
    "phase_gate",
    "phase_names",
    "phase_signals",
    "slot",
    "when",
    "when_field",
]
