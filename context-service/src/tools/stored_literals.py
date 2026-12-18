"""Find the secret literals still stored in the registry, by owner and env key.

Violation prevented: Silent Fallback. The one-time export must see exactly what
migration 060 will rewrite and migration 061 will refuse, so both walk the same
places: provider env and engine blocks, MCP env and headers, and pin closures.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Iterator

from ..core.secret_refs import secret_literal_problem


@dataclass(frozen=True)
class StoredLiteral:
    owner_kind: str  # "provider" or "mcp"
    owner_id: str
    env_key: str  # engine blocks are "<engine>.<KEY>", matching migration 060
    value: str

    @property
    def path(self) -> str:
        return f"{self.owner_kind}/{self.owner_id}/{self.env_key}"


async def registry_literals(conn) -> list[StoredLiteral]:
    """Literals in providers and MCP servers: the values the operator must save to the worker."""
    found: list[StoredLiteral] = []
    for row in await conn.fetch("SELECT id, env_vars, engines FROM providers ORDER BY id"):
        found.extend(_provider_literals(row["id"], _json(row["env_vars"]), _json(row["engines"])))
    for row in await conn.fetch("SELECT name, env_vars, headers FROM mcp_servers ORDER BY name"):
        found.extend(_literals("mcp", row["name"], "", {**_json(row["env_vars"]), **_json(row["headers"])}))
    return found


async def pin_literals(conn) -> list[tuple[str, StoredLiteral]]:
    """`(short pin id, literal)` for each literal frozen inside a pin closure."""
    found: list[tuple[str, StoredLiteral]] = []
    for row in await conn.fetch("SELECT id, closure FROM pins WHERE closure IS NOT NULL"):
        found.extend((str(row["id"])[:8], lit) for lit in _closure_literals(_json(row["closure"])))
    return found


def _provider_literals(provider_id: str, env: dict, engines: dict) -> Iterator[StoredLiteral]:
    yield from _literals("provider", provider_id, "", env)
    for engine_id, block in engines.items():
        if isinstance(block, dict):
            yield from _literals("provider", provider_id, f"{engine_id}.", block.get("env_vars"))


def _literals(kind: str, owner: str, key_prefix: str, env: object) -> Iterator[StoredLiteral]:
    for key, value in (env if isinstance(env, dict) else {}).items():
        if secret_literal_problem(str(key), value) is not None and isinstance(value, str):
            yield StoredLiteral(kind, owner, f"{key_prefix}{key}", value)


def _closure_literals(node: object) -> Iterator[StoredLiteral]:
    if isinstance(node, list):
        for item in node:
            yield from _closure_literals(item)
    elif isinstance(node, dict):
        yield from _record_literals(node)
        for value in node.values():
            yield from _closure_literals(value)


def _record_literals(record: dict) -> Iterator[StoredLiteral]:
    for kind, owner, key_prefix, env in record_env_blocks(record):
        yield from _literals(kind, owner, key_prefix, env)


def record_env_blocks(record: dict) -> Iterator[tuple[str, str, str, dict]]:
    """`(kind, owner, key prefix, env dict)` for each env map a resolved provider or MCP record carries.

    The dicts are the record's own, so a caller may rewrite values in place.
    """
    if {"agent_provider", "env_vars", "id"} <= record.keys():
        yield from _provider_blocks(str(record["id"]), record["env_vars"], record.get("engines"))
    elif {"transport", "name"} <= record.keys():
        for field in ("env_vars", "headers"):
            if isinstance(record.get(field), dict):
                yield "mcp", str(record["name"]), "", record[field]


def _provider_blocks(provider_id: str, env: object, engines: object) -> Iterator[tuple[str, str, str, dict]]:
    if isinstance(env, dict):
        yield "provider", provider_id, "", env
    for engine_id, block in (engines if isinstance(engines, dict) else {}).items():
        if isinstance(block, dict) and isinstance(block.get("env_vars"), dict):
            yield "provider", provider_id, f"{engine_id}.", block["env_vars"]


def _json(value: object) -> dict:
    decoded = json.loads(value) if isinstance(value, str) else value
    return decoded if isinstance(decoded, dict) else {}
