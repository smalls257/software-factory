"""Move literals frozen inside pins into the operator's secrets file and point the pins at references.

Violation prevented: Silent Fallback. Migration 061 stops the service at boot over a literal that only a
pin holds, and the operator had no way to clear it short of editing JSON by hand. Clearing by deleting
the value would destroy a key, so adoption does the opposite: the value is exported first, under a name,
and only then does the pin carry `secret://<name>`. A pin keeps the key it was cut with: when that key
differs from the current stored one for the same provider and env key, it gets its own suffixed name.
"""
from __future__ import annotations

import json
from typing import Callable, TextIO

from ..core.secret_refs import SECRET_REF_PREFIX, secret_literal_problem
from ..core.secret_view import generated_secret_name
from .stored_literals import StoredLiteral, pin_literals, record_env_blocks

# (literal path, value): held in memory only, so the value itself is the identity and nothing is derived from it.
AdoptedKey = tuple[str, str]


async def adopt_pin_literals(
    conn, out: TextIO, err: TextIO, renames: dict[str, str], taken_names: set[str], write_line: Callable[[str, str], None],
) -> int:
    """Export each pin-only literal through `write_line(name, value)`, then point the pins at references.

    `taken_names` are the names the registry export already used; returns how many names were added.
    """
    adopted = _assign_names(await pin_literals(conn), renames, taken_names)
    for literal, name in adopted.values():
        write_line(name, literal.value)
    out.flush()
    await _rewrite_pins(conn, {key: name for key, (_, name) in adopted.items()})
    for literal, name in adopted.values():
        err.write(f"adopted pin literal {literal.path} -> {name} ({name.upper()})\n")
    return len(adopted)


def _assign_names(
    pinned: list[tuple[str, StoredLiteral]], renames: dict[str, str], taken_names: set[str],
) -> dict[AdoptedKey, tuple[StoredLiteral, str]]:
    adopted: dict[AdoptedKey, tuple[StoredLiteral, str]] = {}
    taken = set(taken_names)
    for _, literal in pinned:
        key = (literal.path, literal.value)
        if key not in adopted:
            adopted[key] = (literal, _unique_name(literal, renames, taken))
            taken.add(adopted[key][1])
    return adopted


def _unique_name(literal: StoredLiteral, renames: dict[str, str], taken: set[str]) -> str:
    base = renames.get(literal.path) or _generated(literal, literal.env_key)
    if base not in taken:
        return base
    # A numeric suffix, not a digest of the value: the name is stored in the pin, so it must reveal nothing about the key.
    return next(name for n in range(2, 1000) if (name := _generated(literal, f"{literal.env_key}_{n}")) not in taken)


def _generated(literal: StoredLiteral, env_key: str) -> str:
    owner = f"mcp_{literal.owner_id}" if literal.owner_kind == "mcp" else literal.owner_id
    return generated_secret_name(owner, env_key)


async def _rewrite_pins(conn, name_by_key: dict[AdoptedKey, str]) -> None:
    for row in await conn.fetch("SELECT id, closure FROM pins WHERE closure IS NOT NULL"):
        closure = json.loads(row["closure"]) if isinstance(row["closure"], str) else row["closure"]
        if _point_at_references(closure, name_by_key):
            await conn.execute("UPDATE pins SET closure = $1::jsonb WHERE id = $2", json.dumps(closure), row["id"])


def _point_at_references(node: object, name_by_key: dict[AdoptedKey, str]) -> bool:
    changed = False
    for child in node if isinstance(node, list) else node.values() if isinstance(node, dict) else ():
        changed |= _point_at_references(child, name_by_key)
    if isinstance(node, dict):
        changed |= _rewrite_record(node, name_by_key)
    return changed


def _rewrite_record(record: dict, name_by_key: dict[AdoptedKey, str]) -> bool:
    changed = False
    for kind, owner, key_prefix, env in record_env_blocks(record):
        for key, value in env.items():
            name = name_by_key.get((f"{kind}/{owner}/{key_prefix}{key}", value)) if isinstance(value, str) else None
            if name and secret_literal_problem(str(key), value) is not None:
                env[key] = f"{SECRET_REF_PREFIX}{name}"
                changed = True
    return changed

