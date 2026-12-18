"""Which engine an agent node runs on: read from the pin, never from the worker's environment.

Violation prevented: Distributed Monolith (a run-wide env var deciding every node's engine) and
Silent Fallback (a missing or unknown stamp quietly running on some default engine). A stamped
node reads `resolved_engine` and nothing else; a pin with no stamp or a bad one is an `Err`, and
the requeue message below tells the operator how to get a fresh pin. This is the one module that
reads engine identity (the pin stamp and the node-env stamp); a guard rule keeps it that way.

`engine_from_environment` is deliberately not the pin path, so its name carries the reason: it is
the risk scorer's recipe path (design section 10 O1), the only caller allowed to read ambient switches.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from factory.engines.types import ENGINE_NAMES, EngineName
from factory.result import Err, Ok, Result

# Node-env keys, not process env: the engine travels with the node's own env dict (design R8).
ENGINE_STAMP_KEY = "FACTORY_ENGINE"
ENGINE_BIN_KEY = "FACTORY_ENGINE_BIN"
ENGINE_ENV_KEYS = frozenset({ENGINE_STAMP_KEY, ENGINE_BIN_KEY})
# Same wording pattern as provider pinning in `generic_agent_setup._pinned_env_or_raise`.
PIN_PREDATES_ENGINE_STAMPING = "This run's pin predates engine stamping; requeue the task to cut a fresh pin."


def pinned_engine_stamp(closure_node_config: Mapping[str, Any]) -> Any:
    """The raw stamp a closure node's config carries, for copying into a node_config; validation is `engine_for_node`."""
    return closure_node_config.get("resolved_engine")


def has_engine_stamp(node_config: Mapping[str, Any]) -> bool:
    """True when the pin stamped this node's engine; False means the pin was cut before stamping existed."""
    return node_config.get("resolved_engine") is not None


def engine_for_node(node_config: dict) -> Result[EngineName]:
    """The engine one agent node runs on: its pin stamp. An unstamped pin is an Err, never a guess."""
    if not has_engine_stamp(node_config):
        return Err(f"agent node {_node_label(node_config)!r} has no resolved_engine")
    return _validated_stamp(node_config["resolved_engine"], node_config)


def engine_of_closure_node(node: dict) -> Result[EngineName]:
    """`engine_for_node` for a node as it appears in a pinned Loop closure."""
    return engine_for_node(node_config_of_closure_node(node))


def node_config_of_closure_node(node: dict) -> dict:
    """The few node_config fields that decide a node's provider env and engine, from a closure node."""
    config = node.get("config") or {}
    return {
        "node_name": node.get("name"),
        "model": (config.get("model_binding") or {}).get("model"),
        "resolved_provider": config.get("resolved_provider"),
        "resolved_engine": pinned_engine_stamp(config),
    }


def _node_label(node_config: Mapping[str, Any]) -> str:
    return node_config.get("node_name") or "<unnamed>"


def _validated_stamp(stamp: Any, node_config: dict) -> Result[EngineName]:
    name = stamp.get("name") if isinstance(stamp, Mapping) else None
    if name in ENGINE_NAMES:
        return Ok(name)
    return Err(f"agent node {_node_label(node_config)!r} has resolved_engine {stamp!r}; "
               f"engine must be one of {list(ENGINE_NAMES)}")


def engine_of_env(env: Mapping[str, Any] | None) -> EngineName:
    """The engine a node's env was stamped with. An unstamped env is a setup bug, so it raises."""
    stamp = (env or {}).get(ENGINE_STAMP_KEY)
    if stamp not in ENGINE_NAMES:
        raise ValueError(f"{ENGINE_STAMP_KEY}={stamp!r} is not one of {list(ENGINE_NAMES)}")
    return stamp


def env_selects_cli(env: Mapping[str, Any] | None) -> bool:
    """True when this env runs the CLI engine: its stamp, or for an unstamped env the ambient switch."""
    data = env or {}
    if data.get(ENGINE_STAMP_KEY):
        return engine_of_env(data) == "cli"
    return str(data.get("FACTORY_AGENT_BACKEND") or "").strip().lower() == "cli"


def engine_from_environment(env: Mapping[str, Any] | None, process_backend_is_cli: Callable[[], bool]) -> EngineName:
    """The old environment-based choice, kept for `score_pull_request_risk`, its only caller (design O1).

    It reads ambient switches on purpose; pinned agent nodes must never come through here.
    `process_backend_is_cli` is a callable, not a bool, so a stamped env never forces the
    process-global backend to be built; it is passed in because the backend module imports an
    I/O client and this module sits under the pure composition core.
    """
    data = env or {}
    # The risk scorer stamps the run's engine (D1) when it knows it; that beats any ambient switch.
    if data.get(ENGINE_STAMP_KEY):
        return engine_of_env(data)
    override = str(data.get("FACTORY_AGENT_BACKEND") or "").strip().lower()
    if override in ENGINE_NAMES:
        return override
    return "cli" if _ambient_uses_cli(data, process_backend_is_cli) else "pi"


def _ambient_uses_cli(data: Mapping[str, Any], process_backend_is_cli: Callable[[], bool]) -> bool:
    """Ambient switches only: SSO without a base URL, or a process-global CLI backend (risk scorer path)."""
    auth_mode = str(data.get("FACTORY_AUTH_MODE") or "").strip().lower()
    if auth_mode == "ambient_sso" and not (data.get("PI_BASE_URL") or data.get("OPENAI_BASE_URL")):
        return True
    return process_backend_is_cli()
