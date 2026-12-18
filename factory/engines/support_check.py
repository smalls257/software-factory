"""Refuse a run whose pinned engines the sandbox does not declare (design D7).

Violation prevented: Distributed Monolith. "Docker runs pi, Codespaces runs cli" used to be a rule
written in worker code, so adding an engine to an image meant a worker edit. Here the check
compares two sets, the engines the pin names and the engines the sandbox declares, and nothing in
it knows what a sandbox mode is. An unlabeled or empty declaration is refused, never assumed to
be a default engine (Silent Fallback).
"""

from __future__ import annotations

from factory.cycle_provider_env import NonRetryableCycleError
from factory.closure_provider_checks import closure_agent_nodes
from factory.engines.selection import PIN_PREDATES_ENGINE_STAMPING, engine_of_closure_node, has_engine_stamp, node_config_of_closure_node
from factory.engines.types import EngineName, EngineSupport
from factory.result import Err, Ok

# `pi` is a neutral id, not a vendor name. `cli` has no default on purpose: its binary name is
# registry data (D3), and a worker that guessed one would be naming a vendor in code.
_NEUTRAL_BINARY: dict[EngineName, str] = {"pi": "pi"}


def require_run_supported(closure: dict, support: EngineSupport) -> None:
    """Raise NonRetryableCycleError naming the first agent whose engine `support` lacks."""
    declared = sorted(support.toolchains)
    for node in closure_agent_nodes(closure):
        engine = pinned_engine(node)
        if engine not in support.toolchains:
            raise NonRetryableCycleError(
                f"{support.source} declares engines {declared}; agent {node.get('name')!r} is pinned to {engine!r}"
            )


def pinned_engine(agent_node: dict) -> EngineName:
    """The engine one agent node was pinned to. A pin cut before engine stamping is refused, not guessed."""
    match engine_of_closure_node(agent_node):
        case Ok(engine):
            return engine
        case Err(error):
            hint = "" if has_engine_stamp(node_config_of_closure_node(agent_node)) else f". {PIN_PREDATES_ENGINE_STAMPING}"
            raise NonRetryableCycleError(f"{error}{hint}")


def run_engine(closure: dict) -> EngineName | None:
    """The single engine every pinned agent of this run uses; None for a run with no agents."""
    engines = {pinned_engine(node) for node in closure_agent_nodes(closure)}
    if len(engines) > 1:
        raise NonRetryableCycleError(f"one engine per run, but this pin mixes {sorted(engines)}")
    return next(iter(engines), None)


def engine_binaries(closure: dict) -> dict[EngineName, str]:
    """The binary name each pinned engine runs, taken from the pin's provider snapshots (D3)."""
    binaries: dict[EngineName, str] = {}
    for node in closure_agent_nodes(closure):
        engine = pinned_engine(node)
        blocks = ((node.get("config") or {}).get("resolved_provider") or {}).get("engines") or {}
        binary = (blocks.get(engine) or {}).get("bin") or _NEUTRAL_BINARY.get(engine)
        if binary:
            binaries[engine] = binary
    return binaries
