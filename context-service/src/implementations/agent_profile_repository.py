import json as _json

import asyncpg


class PostgresAgentProfileRepository:
    """Agent scoring profile persistence in Postgres."""

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def get_agent_profile(self, role: str):
        async with self._pool.acquire() as conn:
            return await conn.fetchrow(
                "SELECT * FROM agent_scoring_profiles WHERE role = $1",
                role,
            )

    async def list_agent_profiles(self):
        async with self._pool.acquire() as conn:
            return await conn.fetch("SELECT * FROM agent_scoring_profiles ORDER BY role")

    async def upsert_agent_profile(self, role: str, data: dict) -> None:
        trigger_cfg = _json.dumps(data.get("trigger_config", {}))
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO agent_scoring_profiles (
                    role, display_name, description, system_prompt,
                    timeout_seconds, is_active, trigger_config, updated_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,now())
                ON CONFLICT (role) DO UPDATE SET
                    display_name        = EXCLUDED.display_name,
                    description         = EXCLUDED.description,
                    system_prompt       = EXCLUDED.system_prompt,
                    timeout_seconds     = EXCLUDED.timeout_seconds,
                    is_active           = EXCLUDED.is_active,
                    trigger_config      = EXCLUDED.trigger_config,
                    updated_at          = now()
                """,
                role,
                data["display_name"],
                data.get("description", ""),
                data.get("system_prompt", ""),
                data.get("timeout_seconds", 180),
                data.get("is_active", True),
                trigger_cfg,
            )

    async def delete_agent_profile(self, role: str) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM agent_scoring_profiles WHERE role = $1", role
            )
