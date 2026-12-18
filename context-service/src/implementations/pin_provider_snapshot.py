"""Pin-time provider snapshot: every agent node carries the provider record it
will run on, read inside the cut's own transaction.

WHY (Distributed Monolith): a pin is read once, but its provider half used to
live in the mutable `providers` table and be re-read mid-run, so a run could
mix v1's model name with v2's endpoint. Reading the row here, on the cut's
connection and before the content hash, makes the pin the only source.
"""
from __future__ import annotations

import json
from typing import Any

from src.core.pin_resolver import RefNotFound

_PROVIDER_SQL = (
    "SELECT id, display_name, agent_provider, base_url, env_vars, available_models, engines, is_active "
    "FROM providers WHERE id = $1"
)
_DEFAULT_PROVIDER_SQL = (
    "SELECT id, display_name, agent_provider, base_url, env_vars, available_models, engines, is_active "
    "FROM providers WHERE is_default = TRUE"
)


class ProviderNotPinnable(RefNotFound):
    """An agent names a provider that is missing or inactive, or no default exists.

    Subclasses RefNotFound only because routers/pins.py already maps it to a
    422 at cut; the message names the agent and the provider id.
    """

    def __init__(self, agent: str, provider_id: str | None):
        self.agent = agent
        self.provider_id = provider_id
        super().__init__(f"agent '{agent}' provider '{provider_id}' is missing or inactive")


class AgentModelNotDeclared(RefNotFound):
    """An agent declares no model in its model_binding.

    WHY (Silent Fallback): an agent without a model used to borrow whichever
    model the run's first agent had, so it worked only inside some loops and
    crashed mid-run, after a pull request was open, inside others. Refusing the
    cut makes the gap visible before any work starts. A 422, like other refs.
    """

    def __init__(self, agent: str):
        self.agent = agent
        super().__init__(f"agent '{agent}' declares no model; set model_binding.model on the agent")


async def snapshot_closure_providers(conn, closure: dict) -> dict:
    """Return the closure with `config.resolved_provider` on every agent node, nested loops included."""
    nodes = [await _snapshot_node(conn, node) for node in closure.get("nodes") or []]
    return {**closure, "nodes": nodes}


async def _snapshot_node(conn, node: dict) -> dict:
    if node.get("kind") == "loop" and isinstance(node.get("closure"), dict):
        return {**node, "closure": await snapshot_closure_providers(conn, node["closure"])}
    if node.get("kind") != "agent":
        return node
    config = node.get("config") or {}
    _require_declared_model(_agent_name(node), config)
    provider = await _fetch_provider(conn, _agent_name(node), _bound_provider_id(config))
    return {**node, "config": {**config, "resolved_provider": provider}}


def _agent_name(node: dict) -> str:
    return str(node.get("name") or node.get("id"))


def _binding(config: dict) -> dict:
    binding = config.get("model_binding")
    return binding if isinstance(binding, dict) else {}


def _bound_provider_id(config: dict) -> str | None:
    return _binding(config).get("provider_id") or None


def _require_declared_model(agent: str, config: dict) -> None:
    if not str(_binding(config).get("model") or "").strip():
        raise AgentModelNotDeclared(agent)


async def _fetch_provider(conn, agent: str, provider_id: str | None) -> dict:
    row = await (conn.fetchrow(_PROVIDER_SQL, provider_id) if provider_id else conn.fetchrow(_DEFAULT_PROVIDER_SQL))
    if row is None or not row["is_active"]:
        raise ProviderNotPinnable(agent, provider_id)
    return _provider_record(row)


def _provider_record(row: Any) -> dict:
    return {
        "id": row["id"],
        "display_name": row["display_name"],
        "agent_provider": row["agent_provider"],
        "base_url": row["base_url"],
        "env_vars": _decode(row["env_vars"], {}),
        "available_models": _decode(row["available_models"], []),
        "engines": _decode(row["engines"], {}),
    }


def _decode(value: Any, default: Any) -> Any:
    if value is None:
        return default
    return json.loads(value) if isinstance(value, str) else value
