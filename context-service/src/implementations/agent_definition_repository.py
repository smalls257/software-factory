import json as _json
from dataclasses import dataclass

import asyncpg

_JSONB_COLUMNS = (
    "prompt", "params", "model_binding", "skills",
    "output_contract", "execution_environment", "derived_from",
)


class PostgresAgentDefinitionRepository:
    """Agents registry persistence in Postgres."""

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def get_agent_definition(self, name: str, namespace: str = "local", version: int | None = None):
        """Highest version when version is None — an unpinned ref means latest."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT * FROM agents
                WHERE namespace = $1 AND name = $2 AND ($3::int IS NULL OR version = $3)
                ORDER BY version DESC
                LIMIT 1
                """,
                namespace, name, version,
            )
        return _decode(row)

    async def list_agent_definitions(self, namespace: str = "local"):
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM agents WHERE namespace = $1 ORDER BY name, version DESC",
                namespace,
            )
        return [_decode(r) for r in rows]
    async def publish_agent_definition(self, definition: dict) -> "Ok | Err":
        """C9: new content gets a new version number; a published version is never rewritten.

        Violation prevented: Distributed Monolith. A pin names `name@version`, so if
        that row can change, one pin means two things over time.
        """
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", _lock_key(definition))
            return await self._publish_locked(conn, definition)

    async def _publish_locked(self, conn, definition: dict) -> "Ok | Err":
        latest = await _fetch_version(conn, definition, None)
        if definition.get("version") is None:
            return await self._publish_next(conn, definition, latest)
        stored = await _fetch_version(conn, definition, definition["version"])
        if stored is None:
            return Ok(await _insert(conn, definition))
        if _same_content(definition, stored):
            return Ok(stored)
        return Err(f"conflict: {definition['name']}@{definition['version']} already exists with different content")

    async def _publish_next(self, conn, definition: dict, latest: dict | None) -> "Ok | Err":
        if latest is not None and _same_content(definition, latest):
            return Ok(latest)
        next_version = 1 if latest is None else latest["version"] + 1
        return Ok(await _insert(conn, {**definition, "version": next_version}))

    async def bind_model(self, namespace: str, name: str, version: int, binding: dict) -> "Ok | Err":
        """Supply the model of a version that declared none; never replace one.

        A version with no model is refused at pin, so no run can have pinned it and
        filling it in changes nothing any run saw. Loops pin exact versions, which is
        why publishing a newer bound version cannot serve them.
        """
        async with self._pool.acquire() as conn, conn.transaction():
            stored = _decode(await conn.fetchrow(
                "SELECT * FROM agents WHERE namespace = $1 AND name = $2 AND version = $3 FOR UPDATE",
                namespace, name, version))
            if stored is None:
                return Err(f"not found: agent {namespace}/{name}@{version}")
            return await _bind_unbound(conn, stored, binding)

    async def reseed_kit_agent(self, definition: dict) -> None:
        """Overwrite one version in place.

        Only the starter-kit seeder and git sync may do this: they re-derive the row from
        files in the repo, so the file, not the stored row, is the owner of that content.
        Anything an operator authors goes through `publish_agent_definition`.
        """
        async with self._pool.acquire() as conn:
            await _insert(conn, definition, overwrite=True)

    async def upsert_agent_definition(self, definition: dict) -> None:
        """Kept for git sync and test seeding, which re-derive rows from files."""
        await self.reseed_kit_agent(definition)


@dataclass(frozen=True)
class Ok:
    value: dict


@dataclass(frozen=True)
class Err:
    error: str


_CONTENT_KEYS = ("prompt", "params", "model_binding", "skills", "output_contract", "execution_environment")
_INSERT_SQL = """
    INSERT INTO agents (
        namespace, name, version, description,
        prompt, params, model_binding, skills,
        output_contract, execution_environment, derived_from,
        is_active
    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
"""
_OVERWRITE_SQL = _INSERT_SQL + """
    ON CONFLICT (namespace, name, version) DO UPDATE SET
        description = EXCLUDED.description,
        prompt = EXCLUDED.prompt,
        params = EXCLUDED.params,
        model_binding = EXCLUDED.model_binding,
        skills = EXCLUDED.skills,
        output_contract = EXCLUDED.output_contract,
        execution_environment = EXCLUDED.execution_environment,
        derived_from = EXCLUDED.derived_from,
        is_active = EXCLUDED.is_active,
        updated_at = NOW()
"""


def _lock_key(definition: dict) -> str:
    return f"agent:{definition.get('namespace', 'local')}:{definition['name']}"


async def _fetch_version(conn, definition: dict, version: int | None) -> dict | None:
    row = await conn.fetchrow(
        "SELECT * FROM agents WHERE namespace = $1 AND name = $2 AND ($3::int IS NULL OR version = $3) "
        "ORDER BY version DESC LIMIT 1",
        definition.get("namespace", "local"), definition["name"], version,
    )
    return _decode(row)


async def _insert(conn, definition: dict, overwrite: bool = False) -> dict:
    encoded = [None if (p := definition.get(c)) is None else _json.dumps(p) for c in _JSONB_COLUMNS]
    namespace, version = definition.get("namespace", "local"), definition.get("version", 1)
    await conn.execute(
        _OVERWRITE_SQL if overwrite else _INSERT_SQL,
        namespace, definition["name"], version, definition.get("description", ""),
        *encoded, definition.get("is_active", True),
    )
    return await _fetch_version(conn, {**definition, "namespace": namespace}, version)


async def _bind_unbound(conn, stored: dict, binding: dict) -> "Ok | Err":
    declared = (stored.get("model_binding") or {}).get("model")
    if declared and stored["model_binding"] != binding:
        return Err(f"conflict: {stored['name']}@{stored['version']} already declares model '{declared}'")
    await conn.execute(
        "UPDATE agents SET model_binding = $1::jsonb, updated_at = NOW() "
        "WHERE namespace = $2 AND name = $3 AND version = $4",
        _json.dumps(binding), stored["namespace"], stored["name"], stored["version"])
    return Ok(_decode(await conn.fetchrow(
        "SELECT * FROM agents WHERE namespace = $1 AND name = $2 AND version = $3",
        stored["namespace"], stored["name"], stored["version"])))


def _same_content(definition: dict, stored: dict) -> bool:
    if definition.get("description", "") != stored.get("description", ""):
        return False
    return all(definition.get(k) == stored.get(k) for k in _CONTENT_KEYS)


def _decode(row):
    """asyncpg returns JSONB as str unless a codec is registered; decode here so
    callers never have to know which."""
    if row is None:
        return None
    decoded = dict(row)
    for column in _JSONB_COLUMNS:
        value = decoded.get(column)
        if isinstance(value, str):
            decoded[column] = _json.loads(value)
    return decoded
