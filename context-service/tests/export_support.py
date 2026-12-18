"""Shared setup for the export tool's database tests: planted rows, a rolled-back connection, one run."""
from __future__ import annotations

import io
import json
from contextlib import asynccontextmanager

import asyncpg

from src.tools import export_stored_secrets as tool
from tests.loop_version_support import plant_loop_version

from .conftest import DB_URL

SENTINEL = "sentinel-0123456789abcdef0123456789abcdef"
OTHER = "sentinel-other-0123456789abcdef012345678"


@asynccontextmanager
async def rolled_back_conn():
    connection = await asyncpg.connect(DB_URL)
    transaction = connection.transaction()
    await transaction.start()
    # Only the planted rows may be exported: any literal already in the test database is not this test's business.
    await connection.execute("UPDATE providers SET env_vars = '{}'::jsonb, engines = '{}'::jsonb")
    await connection.execute("UPDATE mcp_servers SET env_vars = '{}'::jsonb, headers = '{}'::jsonb")
    await connection.execute("DELETE FROM pins WHERE closure::text ~ 'secret|key|token'")
    await plant_loop_version(connection)
    try:
        yield connection
    finally:
        await transaction.rollback()
        await connection.close()


async def plant(conn, env=None, headers=None, engines=None):
    await conn.execute(
        "INSERT INTO providers (id, display_name, agent_provider, env_vars, available_models, engines) "
        "VALUES ('hosted', 'h', 'hosted_engine', $1::jsonb, '[]'::jsonb, $2::jsonb)",
        json.dumps(env if env is not None else {"MODEL_API_KEY": SENTINEL, "MODEL_HOST": "http://h"}), json.dumps(engines or {}))
    await conn.execute(
        "INSERT INTO mcp_servers (id, name, transport, headers) VALUES (gen_random_uuid(), 'test-gh', 'sse', $1::jsonb)",
        json.dumps(headers if headers is not None else {"Authorization": OTHER}))


async def run(conn, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    count = await tool.export_stored_secrets(conn, out, err, **kwargs)
    return count, out.getvalue(), err.getvalue()


async def plant_pin(conn, literal, provider_id="hosted", content_hash="stale-pin-test"):
    closure = {"nodes": [{"kind": "agent", "config": {"resolved_provider": {
        "id": provider_id, "agent_provider": "hosted_engine", "env_vars": {"MODEL_API_KEY": literal}, "engines": {}}}}]}
    await conn.execute(
        "INSERT INTO pins (namespace, loop_version_id, bound_params, closure, content_hash) "
        "SELECT 'local', id, '{}'::jsonb, $1::jsonb, $2 FROM loop_versions LIMIT 1", json.dumps(closure), content_hash)


async def pin_env(conn, content_hash="stale-pin-test"):
    closure = json.loads(await conn.fetchval("SELECT closure FROM pins WHERE content_hash = $1", content_hash))
    return closure["nodes"][0]["config"]["resolved_provider"]["env_vars"]
