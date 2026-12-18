"""Pin-time engine stamp: every agent node carries the one engine its run chose,
and a run that cannot honor the choice is refused before a pin exists.

WHY (Distributed Monolith): the engine is a per-run placement, so it must not live
in a published, immutable agent or loop. Stamping `config.resolved_engine` on each
node puts the choice inside the hashed closure: the same loop and params with another
engine is a different pin, and the worker reads one field instead of re-deriving it.
WHY REFUSE (Silent Fallback): a constraint only refuses. Nothing here ever swaps in a
different engine, because a default nobody chose is a run nobody can explain.
"""
from __future__ import annotations

import json

from src.core.engines import KNOWN_ENGINES, SHIPPED_LEGACY_EXTENSIONS


class EngineRefusal(Exception):
    """A run's engine cannot be honored. `code` is the stable wire name; the message
    names the agent and provider so the operator knows which registry row to fix."""

    code = "engine_refused"


class EngineUnknown(EngineRefusal):
    code = "engine_unknown"

    def __init__(self, engine: object):
        super().__init__(f"engine '{engine}' is not one of {list(KNOWN_ENGINES)}")


class EngineNotSupportedByAgent(EngineRefusal):
    code = "engine_not_supported_by_agent"

    def __init__(self, agent: str, supported: list, engine: str):
        super().__init__(f"agent '{agent}' supports engines {supported}; this run chose '{engine}'")


class ProviderDoesNotServeEngine(EngineRefusal):
    code = "provider_does_not_serve_engine"

    def __init__(self, provider_id: str, engine: str, agent: str):
        super().__init__(f"provider '{provider_id}' does not serve engine '{engine}' (agent '{agent}')")


class AgentContractNotNeutral(EngineRefusal):
    code = "agent_contract_not_neutral"

    def __init__(self, agent_ref: str, engine: str):
        super().__init__(
            f"agent '{agent_ref}' has a pi-only extension and no output_contract.schema; "
            f"it cannot run on '{engine}'"
        )


def snapshot_closure_engines(closure: dict, engine: object) -> dict:
    """Return the closure with `config.resolved_engine` on every agent node, nested loops included.

    A missing engine stamps nothing: dry-run previews have none, and a pin without a
    stamp is the legacy shape the worker bridge still understands.
    """
    if engine is None:
        return closure
    if engine not in KNOWN_ENGINES:
        raise EngineUnknown(engine)
    return _stamp_closure(closure, str(engine))


def _stamp_closure(closure: dict, engine: str) -> dict:
    return {**closure, "nodes": [_stamp_node(node, engine) for node in closure.get("nodes") or []]}


def _stamp_node(node: dict, engine: str) -> dict:
    if node.get("kind") == "loop" and isinstance(node.get("closure"), dict):
        return {**node, "closure": _stamp_closure(node["closure"], engine)}
    if node.get("kind") != "agent":
        return node
    config = node.get("config") or {}
    _require_honorable(_agent_name(node), config, engine)
    return {**node, "config": {**config, "resolved_engine": {"name": engine}}}


def _require_honorable(agent: str, config: dict, engine: str) -> None:
    _require_agent_supports(agent, config, engine)
    _require_neutral_contract(agent, config, engine)
    _require_provider_serves(agent, config, engine)


def _agent_name(node: dict) -> str:
    return str(node.get("name") or node.get("id"))


def _object(value: object) -> dict:
    decoded = json.loads(value) if isinstance(value, str) else value
    return decoded if isinstance(decoded, dict) else {}


def _require_agent_supports(agent: str, config: dict, engine: str) -> None:
    supported = _object(config.get("execution_environment")).get("engines")
    if supported is not None and engine not in supported:
        raise EngineNotSupportedByAgent(agent, list(supported), engine)


def _require_neutral_contract(agent: str, config: dict, engine: str) -> None:
    extension = _object(config.get("skills")).get("pi_extension")
    has_schema = bool(_object(config.get("output_contract")).get("schema"))
    if engine == "pi" or has_schema or not extension or extension in SHIPPED_LEGACY_EXTENSIONS:
        return
    raise AgentContractNotNeutral(f"{agent}@{config.get('version')}", engine)


def _require_provider_serves(agent: str, config: dict, engine: str) -> None:
    provider = config.get("resolved_provider") or {}
    if engine not in (provider.get("engines") or {}):
        raise ProviderDoesNotServeEngine(str(provider.get("id")), engine, agent)
