"""Pin persistence: resolve every referenced definition and write the pin as
one atomic unit.

WHY ONE TRANSACTION (`async with conn.transaction()`): cutting a pin reads
every referenced definition — agents, catalog actions/gates, nested loop
versions — and writes one immutable snapshot. A registry edit landing
mid-resolution (someone republishes `coder` between the third and fourth ref
read) would otherwise produce a torn pin: half resolved against the old
versions, half the new. A torn pin is undetectable after the fact — nothing
in the row records which refs saw which registry state. That is why the
reads below run through the *same* transaction connection rather than
through the other repositories' own `pool.acquire()` calls, which would each
open a separate connection outside this transaction and reopen exactly the
race this repository exists to close.
"""
import hashlib
import json
import logging
from datetime import datetime, timezone
from uuid import UUID

import asyncpg

from src.core.pin_resolver import resolve_closure

# Reuse A3's canonicalization discipline directly rather than writing a third
# copy of it — loop_repository.canonical_json is itself a copy of
# factory/composition/agent_derivation.canonical_json (that module is not
# importable from the deployed context-service image), so importing the
# function ties this module to loop_repository's copy instead of adding a
# second one of our own that could silently drift. Still JSON-encode with it
# below for the JSONB columns (_encode), so bound_params/closure round-trip
# through the exact same serializer their hash was computed with.
from src.implementations.loop_repository import canonical_json
from src.implementations.pin_definition_reader import cache_fetch, warm_cache
from src.implementations.pin_closure_snapshot import snapshot_resolved_closure

_STORED_CLOSURE_KEYS = (
    "entry_node", "nodes", "edges", "phases", "repeat_config", "outputs", "execution_mode", "required_secrets",
)
_DRY_RUN_PIN_ID = "00000000-0000-0000-0000-000000000000"

logger = logging.getLogger(__name__)


# Shared by cut_pin and get_pin so both return the identical wire shape —
# a pin's own row has no loop name/version (only the loop_version_id FK);
# Task A6 consumes the nested "loop": {"name", "version"} either way.
_PIN_WITH_LOOP_SQL = """
    SELECT p.*, l.name AS loop_name, lv.version AS loop_version
    FROM pins p
    JOIN loop_versions lv ON lv.id = p.loop_version_id
    JOIN loops l ON l.id = lv.loop_id
    WHERE p.id = $1
"""


class PostgresPinRepository:
    """Pins registry persistence in Postgres."""

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def cut_pin(self, loop_version: dict, namespace: str, bound_params: dict) -> dict:
        """Resolve the closure and write the pin in one transaction.

        On a content_hash conflict, returns the existing row — re-pinning
        identical content is idempotent by construction (the UNIQUE
        constraint), not by a check-then-insert race.
        """
        logger.debug(
            "cut_pin: namespace=%s loop=%s version=%s",
            namespace, loop_version.get("name"), loop_version.get("version"),
        )
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                closure = await self._resolve_within_transaction(conn, namespace, loop_version, bound_params)
                content_hash = closure_content_hash(closure)
                row = await self._insert_or_return_existing(
                    conn, namespace, loop_version["id"], bound_params, closure, content_hash,
                )
                # Re-read joined to loops/loop_versions so cut_pin and get_pin
                # return the identical wire shape (Task A6 consumes both).
                joined = await conn.fetchrow(_PIN_WITH_LOOP_SQL, row["id"])
        return _decode(joined)

    async def preview_pin(self, loop_version: dict, namespace: str, bound_params: dict) -> dict:
        """Resolve the closure in a read-only transaction without persisting to `pins`."""
        logger.debug(
            "preview_pin: namespace=%s loop=%s version=%s",
            namespace, loop_version.get("name"), loop_version.get("version"),
        )
        async with self._pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                closure = await self._resolve_within_transaction(conn, namespace, loop_version, bound_params)
                content_hash = closure_content_hash(closure)
        return _json_safe({
            "id": _DRY_RUN_PIN_ID,
            "namespace": namespace,
            "loop_version_id": loop_version.get("id"),
            "loop": {"name": loop_version["name"], "version": loop_version["version"]},
            "bound_params": bound_params,
            "closure": _stored_closure(closure),
            "content_hash": content_hash,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "dry_run": True,
        })

    async def _resolve_within_transaction(self, conn, namespace: str, loop_version: dict, bound_params: dict) -> dict:
        """Warm a ref->definition cache by walking the same graph
        resolve_closure will walk, reading through `conn` so every read is
        part of this transaction. resolve_closure alone decides what counts
        as a complete closure; this pass only fills the cache it reads from,
        and a cache miss surfaces the same RefNotFound a live gap would.

        `bound_params` threads into `warm_cache` too, not just
        `resolve_closure` below — a `${slot}` placeholder must be
        substituted the SAME way to know which further ref to pre-fetch
        through `conn`, or this DB pass would try to `parse_ref("${slot}")`
        itself and crash before ever reaching resolve_closure's own
        substitution (see pin_resolver.substitute_slot_refs's docstring)."""
        cache: dict[str, dict] = {}
        await warm_cache(conn, namespace, loop_version, bound_params, cache, set())
        closure = resolve_closure(loop_version, bound_params, fetch=cache_fetch(cache))
        closure = await snapshot_resolved_closure(conn, namespace, closure, loop_version, bound_params)
        # loop_version["id"] is an asyncpg UUID, not a str — every value that
        # reaches the canonicalizer must already be JSON-safe (see _json_safe).
        return _json_safe(closure)

    async def _insert_or_return_existing(self, conn, namespace, loop_version_id, bound_params, closure, content_hash):
        stored_closure = _stored_closure(closure)
        row = await conn.fetchrow(
            """
            INSERT INTO pins (namespace, loop_version_id, bound_params, closure, content_hash)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (content_hash) DO NOTHING
            RETURNING *
            """,
            namespace, loop_version_id, _encode(bound_params), _encode(stored_closure), content_hash,
        )
        if row is not None:
            return row
        return await conn.fetchrow("SELECT * FROM pins WHERE content_hash = $1", content_hash)

    async def get_pin(self, pin_id: str):
        logger.debug("get_pin: pin_id=%s", pin_id)
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(_PIN_WITH_LOOP_SQL, pin_id)
        return _decode(row)


def _stored_closure(closure: dict) -> dict:
    return {k: v for k, v in closure.items() if k in _STORED_CLOSURE_KEYS}


def _json_safe(value):
    """Rows come back from asyncpg carrying UUID and datetime objects, which
    a plain json.dumps cannot serialize. A pin's closure must be hashable
    and, per test_content_hash_is_stable_across_processes, produce the exact
    same bytes on a second process — str/isoformat give a stable, JSON-safe
    representation rather than letting each leaf's config carry types the
    canonicalizer cannot round-trip."""
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def closure_content_hash(closure: dict) -> str:
    """SHA-256 over the canonical JSON of a resolved closure. Public (like
    loop_repository.canonical_content_hash) so test_pin_repository.py's
    cross-process determinism check can call it directly without a database."""
    return hashlib.sha256(canonical_json(closure).encode()).hexdigest()


def _encode(value):
    return None if value is None else canonical_json(value)


def _decode(row):
    """asyncpg returns JSONB as str and id/loop_version_id as UUID objects
    unless codecs are registered; decode/stringify here so callers — the
    router, and the wire shape Task A6 consumes — never see either."""
    if row is None:
        return None
    decoded = dict(row)
    for column in ("bound_params", "closure"):
        value = decoded.get(column)
        if isinstance(value, str):
            decoded[column] = json.loads(value)
    loop_name = decoded.pop("loop_name", None)
    loop_version = decoded.pop("loop_version", None)
    if loop_name is not None:
        decoded["loop"] = {"name": loop_name, "version": loop_version}
    return _json_safe(decoded)
