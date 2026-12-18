"""Migrations 060 (rewrite exported literals to references) and 061 (refuse to boot over leftovers).

Each test runs inside a transaction that is rolled back, so planted rows and the DDL of 059/061
never outlive the test. The database is the suite's shared test server (conftest.DB_URL), which
refuses the live port in one place.
"""
from __future__ import annotations

import json
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from src.tools.export_digest import ExportDigest
from tests.loop_version_support import plant_loop_version

from .conftest import DB_URL

MIGRATIONS = Path(__file__).parents[1] / "migrations"
SENTINEL = "sentinel-0123456789abcdef0123456789abcdef"
CHANGED = "sentinel-changed-after-export-9999999999"


def _sql(name: str) -> str:
    return next(MIGRATIONS.glob(f"{name}_*.sql")).read_text()


DIGEST = ExportDigest("test-run-key")


@pytest_asyncio.fixture
async def conn():
    connection = await asyncpg.connect(DB_URL)
    transaction = connection.transaction()
    await transaction.start()
    await connection.execute(_sql("059"))
    await DIGEST.install(connection)
    await plant_loop_version(connection)
    try:
        yield connection
    finally:
        await transaction.rollback()
        await connection.close()


async def _plant_provider(conn, pid="hosted", env=None, engines=None):
    await conn.execute(
        "INSERT INTO providers (id, display_name, agent_provider, env_vars, available_models, engines) "
        "VALUES ($1, $1, 'hosted_engine', $2::jsonb, '[]'::jsonb, $3::jsonb)",
        pid, json.dumps(env or {"MODEL_API_KEY": SENTINEL}), json.dumps(engines or {}))


async def _export(conn, kind, owner, key, name, value):
    await conn.execute(
        "INSERT INTO secret_exports (owner_kind, owner_id, env_key, secret_name, value_sha256) VALUES ($1,$2,$3,$4,$5)",
        kind, owner, key, name, DIGEST.of(value))


async def _env(conn, pid):
    return json.loads(await conn.fetchval("SELECT env_vars FROM providers WHERE id = $1", pid))


async def _clear_other_literals(conn):
    await conn.execute("UPDATE providers SET env_vars = '{}'::jsonb, engines = '{}'::jsonb WHERE id NOT LIKE 'test-%' AND id <> 'hosted'")
    await conn.execute("UPDATE mcp_servers SET env_vars = '{}'::jsonb, headers = '{}'::jsonb WHERE name NOT LIKE 'test-%'")


@pytest.mark.asyncio
async def test_060_rewrites_an_exported_value_to_its_exported_name(conn):
    await _plant_provider(conn)
    await _export(conn, "provider", "hosted", "MODEL_API_KEY", "model_api_key", SENTINEL)
    await conn.execute(_sql("060"))
    assert (await _env(conn, "hosted"))["MODEL_API_KEY"] == "secret://model_api_key"


@pytest.mark.asyncio
async def test_060_leaves_a_value_that_changed_after_the_export(conn):
    await _plant_provider(conn, env={"MODEL_API_KEY": CHANGED})
    await _export(conn, "provider", "hosted", "MODEL_API_KEY", "model_api_key", SENTINEL)
    await conn.execute(_sql("060"))
    assert (await _env(conn, "hosted"))["MODEL_API_KEY"] == CHANGED


@pytest.mark.asyncio
async def test_060_leaves_placeholders_and_other_keys_alone(conn):
    await _plant_provider(conn, env={"MODEL_API_KEY": "local", "MODEL_HOST": "http://h"})
    await _export(conn, "provider", "hosted", "MODEL_API_KEY", "x", "local")
    await conn.execute(_sql("060"))
    assert await _env(conn, "hosted") == {"MODEL_API_KEY": "local", "MODEL_HOST": "http://h"}


@pytest.mark.asyncio
async def test_060_rewrites_engine_blocks_and_mcp_servers(conn):
    await _plant_provider(conn, env={"A": "1"}, engines={"pi": {"env_vars": {"MODEL_API_KEY": SENTINEL}, "provider_family": "f"}})
    await _export(conn, "provider", "hosted", "pi.MODEL_API_KEY", "hosted_pi_key", SENTINEL)
    await conn.execute(
        "INSERT INTO mcp_servers (id, name, transport, env_vars, headers) VALUES (gen_random_uuid(), 'test-gh', 'sse', $1::jsonb, $2::jsonb)",
        json.dumps({"GITHUB_TOKEN": SENTINEL}), json.dumps({"Authorization": CHANGED}))
    await _export(conn, "mcp", "test-gh", "GITHUB_TOKEN", "gh_token", SENTINEL)
    await conn.execute(_sql("060"))
    engines = json.loads(await conn.fetchval("SELECT engines FROM providers WHERE id = 'hosted'"))
    assert engines["pi"]["env_vars"]["MODEL_API_KEY"] == "secret://hosted_pi_key" and engines["pi"]["provider_family"] == "f"
    row = await conn.fetchrow("SELECT env_vars, headers FROM mcp_servers WHERE name = 'test-gh'")
    assert json.loads(row["env_vars"]) == {"GITHUB_TOKEN": "secret://gh_token"}
    assert json.loads(row["headers"]) == {"Authorization": CHANGED}


async def _plant_pin(conn):
    closure = {"nodes": [{"kind": "loop", "closure": {"nodes": [{"kind": "agent", "config": {
        "resolved_provider": {"id": "hosted", "agent_provider": "hosted_engine", "env_vars": {"MODEL_API_KEY": SENTINEL}, "engines": {}},
        "resolved_artifacts": {"mcp_servers": [{"name": "test-gh", "transport": "sse", "env_vars": {"GITHUB_TOKEN": SENTINEL}, "headers": {}}]}}}]}}]}
    return await conn.fetchval(
        "INSERT INTO pins (namespace, loop_version_id, bound_params, closure, content_hash) "
        "SELECT 'local', id, '{}'::jsonb, $1::jsonb, $2 FROM loop_versions LIMIT 1 RETURNING id", json.dumps(closure), "t-" + SENTINEL)


@pytest.mark.asyncio
async def test_060_rewrites_nested_pin_closures_without_touching_the_content_hash(conn):
    pin_id = await _plant_pin(conn)
    await _export(conn, "provider", "hosted", "MODEL_API_KEY", "model_api_key", SENTINEL)
    await _export(conn, "mcp", "test-gh", "GITHUB_TOKEN", "gh_token", SENTINEL)
    await conn.execute(_sql("060"))
    row = await conn.fetchrow("SELECT closure::text AS c, content_hash FROM pins WHERE id = $1", pin_id)
    assert SENTINEL not in row["c"] and "secret://model_api_key" in row["c"] and "secret://gh_token" in row["c"]
    assert row["content_hash"] == "t-" + SENTINEL


@pytest.mark.asyncio
async def test_060_is_idempotent(conn):
    await _plant_provider(conn)
    await _export(conn, "provider", "hosted", "MODEL_API_KEY", "model_api_key", SENTINEL)
    await conn.execute(_sql("060"))
    first = await _env(conn, "hosted")
    await conn.execute(_sql("060"))
    assert await _env(conn, "hosted") == first


@pytest.mark.asyncio
async def test_061_refuses_to_boot_listing_owner_and_key_but_never_the_value(conn):
    await _plant_provider(conn)
    with pytest.raises(asyncpg.PostgresError) as raised:
        async with conn.transaction():
            await conn.execute(_sql("061"))
    message = str(raised.value)
    assert "provider/hosted MODEL_API_KEY" in message and SENTINEL not in message


@pytest.mark.asyncio
async def test_061_finds_literals_in_engine_blocks_mcp_headers_and_pins(conn):
    await _plant_provider(conn, env={"A": "1"}, engines={"pi": {"env_vars": {"X_TOKEN": SENTINEL}}})
    await conn.execute(
        "INSERT INTO mcp_servers (id, name, transport, headers) VALUES (gen_random_uuid(), 'test-gh', 'sse', $1::jsonb)",
        json.dumps({"Authorization": f"Bearer {SENTINEL}"}))
    with pytest.raises(asyncpg.PostgresError) as raised:
        async with conn.transaction():
            await conn.execute(_sql("061"))
    assert "provider/hosted pi.X_TOKEN" in str(raised.value) and "mcp/test-gh Authorization" in str(raised.value)


@pytest.mark.asyncio
async def test_061_passes_when_clean_and_drops_the_legacy_tables(conn):
    await _clear_other_literals(conn)
    await conn.execute("DELETE FROM pins WHERE closure::text ~ 'sentinel'")
    await _plant_provider(conn, env={"MODEL_API_KEY": "secret://model_api_key", "FACTORY_AUTH_MODE": "ambient_sso", "K": "local"})
    await conn.execute(_sql("061"))
    legacy = "SELECT count(*) FROM information_schema.tables WHERE table_name IN ('secrets', 'secret_audit_log', 'secret_exports')"
    assert await conn.fetchval(legacy) == 0


@pytest.mark.asyncio
async def test_062_renames_source_auth_modes(conn):
    await conn.execute("ALTER TABLE artifact_sources DROP CONSTRAINT IF EXISTS artifact_sources_auth_mode_check")
    for name, mode in (("test-a", "github_token"), ("test-b", "secret_ref")):
        await conn.execute(
            "INSERT INTO artifact_sources (name, kind, repo_url, auth_mode, auth_secret_ref) VALUES ($1, 'git_repo', 'x', $2, 'ANY_ENV')", name, mode)
    await conn.execute(_sql("062"))
    modes = {r["name"]: (r["auth_mode"], r["auth_secret_ref"]) for r in await conn.fetch("SELECT name, auth_mode, auth_secret_ref FROM artifact_sources WHERE name LIKE 'test-%'")}
    assert modes == {"test-a": ("github_read", None), "test-b": ("none", None)}


@pytest.mark.asyncio
async def test_060_at_a_normal_boot_has_no_key_so_it_rewrites_nothing(conn):
    # The key exists only inside an export run; a boot must never trust a ledger row it cannot verify.
    await conn.execute("SELECT set_config('factory.export_key', '', true)")
    await _plant_provider(conn)
    await _export(conn, "provider", "hosted", "MODEL_API_KEY", "model_api_key", SENTINEL)
    await conn.execute(_sql("060"))
    assert (await _env(conn, "hosted"))["MODEL_API_KEY"] == SENTINEL


@pytest.mark.asyncio
async def test_060_ignores_a_ledger_row_hashed_with_the_wrong_key(conn):
    await _plant_provider(conn)
    await conn.execute(
        "INSERT INTO secret_exports (owner_kind, owner_id, env_key, secret_name, value_sha256) VALUES ('provider','hosted','MODEL_API_KEY','model_api_key',$1)",
        ExportDigest("another-key").of(SENTINEL))
    await conn.execute(_sql("060"))
    assert (await _env(conn, "hosted"))["MODEL_API_KEY"] == SENTINEL
