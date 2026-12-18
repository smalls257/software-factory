"""Resolves refs inside each MCP server's `env` and `headers` before the config is serialized.

Violation prevented: Leaky Narrative. The staged JSON is the only place an MCP credential becomes a value.
"""
from __future__ import annotations

from typing import Any

from factory.secrets.node_env import resolved_layer

_SECRET_BEARING = ("env", "headers")


def resolve_mcp_secrets(servers: dict[str, Any]) -> dict[str, Any]:
    return {name: _resolved_server(name, cfg) for name, cfg in servers.items()}


def _resolved_server(name: str, config: Any) -> Any:
    if not isinstance(config, dict):
        return config
    resolved = {key: resolved_layer(config[key], f"mcp:{name}") for key in _SECRET_BEARING if isinstance(config.get(key), dict)}
    return {**config, **resolved}
