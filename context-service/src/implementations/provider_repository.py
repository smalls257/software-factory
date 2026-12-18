import json as _json
import logging

import asyncpg


class PostgresProviderRepository:
    """Provider registry persistence in Postgres."""

    def __init__(self, pool: asyncpg.Pool, logger: logging.Logger | None = None):
        self._pool = pool
        self._logger = logger or logging.getLogger(__name__)

    async def get_provider(self, id: str):
        self._logger.debug("get_provider: provider_id=%s", id)
        async with self._pool.acquire() as conn:
            return await conn.fetchrow("SELECT * FROM providers WHERE id = $1", id)

    async def list_providers(self):
        self._logger.debug("list_providers: entry")
        async with self._pool.acquire() as conn:
            return await conn.fetch("SELECT * FROM providers ORDER BY is_default DESC, id")

    async def upsert_provider(self, id: str, data: dict) -> None:
        self._logger.debug("upsert_provider: provider_id=%s", id)
        env_vars = _json.dumps(data.get("env_vars", {}))
        models = _json.dumps(data.get("available_models", []))
        engines = _json.dumps(data["engines"]) if data.get("engines") is not None else None
        is_default = data.get("is_default", False)
        async with self._pool.acquire() as conn:
            if is_default:
                await conn.execute(
                    "UPDATE providers SET is_default = false WHERE is_default = true AND id != $1",
                    id,
                )
            await conn.execute(
                """
                INSERT INTO providers (
                    id, display_name, agent_provider, base_url,
                    env_vars, available_models, is_default, is_active, engines, updated_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,COALESCE($9::jsonb, '{}'::jsonb),now())
                ON CONFLICT (id) DO UPDATE SET
                    display_name     = EXCLUDED.display_name,
                    agent_provider   = EXCLUDED.agent_provider,
                    base_url         = EXCLUDED.base_url,
                    env_vars         = EXCLUDED.env_vars,
                    available_models = EXCLUDED.available_models,
                    is_default       = EXCLUDED.is_default,
                    is_active        = EXCLUDED.is_active,
                    engines          = COALESCE($9::jsonb, providers.engines),
                    updated_at       = now()
                """,
                id,
                data["display_name"],
                data["agent_provider"],
                data.get("base_url"),
                env_vars,
                models,
                is_default,
                data.get("is_active", True),
                engines,
            )

    async def patch_provider(self, id: str, patch: dict):
        """Merge `env_vars` key by key (null deletes) and update only the fields the caller sent.

        Violation prevented: Leaky Narrative. A PUT needs the whole row, so a client had to read
        every stored value and send it back; a merge never moves the values through the client.
        """
        self._logger.debug("patch_provider: provider_id=%s fields=%s", id, sorted(patch))
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                if patch.get("is_default"):
                    await conn.execute("UPDATE providers SET is_default = false WHERE id != $1", id)
                await conn.execute(_PATCH_SQL, id, *_patch_args(patch))
                return await conn.fetchrow("SELECT * FROM providers WHERE id = $1", id)

    async def seed_provider(self, id: str, data: dict) -> bool:
        """Insert a built-in provider if it is missing; never touch an existing row.

        Returns True only when this call inserted the row. Operator edits survive
        because an existing id is left exactly as it is.
        """
        self._logger.debug("seed_provider: provider_id=%s", id)
        async with self._pool.acquire() as conn:
            seeded_id = await conn.fetchval(_SEED_SQL, *_seed_args(id, data))
            return seeded_id is not None

    async def delete_provider(self, id: str) -> None:
        self._logger.debug("delete_provider: provider_id=%s", id)
        async with self._pool.acquire() as conn:
            await conn.execute("DELETE FROM providers WHERE id = $1", id)


_PATCH_SQL = """
    UPDATE providers SET
        base_url         = CASE WHEN $2 THEN $3 ELSE base_url END,
        display_name     = COALESCE($4, display_name),
        is_active        = COALESCE($5, is_active),
        is_default       = COALESCE($6, is_default),
        available_models = COALESCE($7::jsonb, available_models),
        env_vars         = jsonb_strip_nulls(env_vars || COALESCE($8::jsonb, '{}'::jsonb)),
        updated_at       = now()
    WHERE id = $1
"""


def _patch_args(patch: dict) -> tuple:
    models = patch.get("available_models")
    env = patch.get("env_vars")
    return (
        "base_url" in patch, patch.get("base_url"), patch.get("display_name"),
        patch.get("is_active"), patch.get("is_default"),
        None if models is None else _json.dumps(models),
        None if env is None else _json.dumps(env),
    )


_SEED_SQL = """
    INSERT INTO providers (
        id, display_name, agent_provider, base_url,
        env_vars, available_models, is_default, is_active, engines, updated_at
    ) VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb, $7, $8, $9::jsonb, now())
    ON CONFLICT (id) DO NOTHING
    RETURNING id
"""


def _seed_args(id: str, data: dict) -> tuple:
    return (
        id,
        data["display_name"],
        data["agent_provider"],
        data.get("base_url"),
        _json.dumps(data.get("env_vars", {})),
        _json.dumps(data.get("available_models", [])),
        data.get("is_default", False),
        data.get("is_active", True),
        _json.dumps(data.get("engines", {})),
    )
