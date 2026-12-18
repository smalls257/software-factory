"""Migration 035 rewrites bare-string available_models entries to {id} objects.

PI_CONTEXT_WINDOW moved from per-provider to per-model (see
factory/nodes/_shared.py::agent_env_overrides). Existing rows predate that
shape and store available_models as a plain JSON array of id strings — this
migration widens them to objects in place.

The migration file's SQL is executed directly (not via _apply_migrations):
src/main.py's context_schema_migrations ledger (20f6b183) applies each file
exactly once per database, ever, so a test that inserts a dirty row and then
calls _apply_migrations would only convert it on the very first run of the
whole suite against a given DB — any later run finds 035 already recorded and
skips it, leaving the freshly-inserted row unconverted and the test flaky.
Running the SQL text directly tests the migration's logic independent of the
ledger's one-shot bookkeeping (that bookkeeping itself is covered generically
by test_migration_ledger.py::test_ledger_records_every_migration_file).
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
import pytest_asyncio

from tests.test_migration_ledger import pool  # noqa: F401 (shared fixture)

_MIGRATION_SQL = (
    Path(__file__).parent.parent / "migrations" / "035_provider_model_context_window.sql"
).read_text()


async def _run_migration(pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_MIGRATION_SQL)


async def _insert_provider(pool, available_models: list) -> str:
    provider_id = f"test-provider-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO providers (id, display_name, agent_provider, available_models)
            VALUES ($1, 'Test Provider', 'openai', $2::jsonb)
            """,
            provider_id,
            json.dumps(available_models),
        )
    return provider_id


async def _read_available_models(pool, provider_id: str):
    async with pool.acquire() as conn:
        raw = await conn.fetchval(
            "SELECT available_models FROM providers WHERE id = $1", provider_id
        )
    return json.loads(raw) if isinstance(raw, str) else raw


@pytest_asyncio.fixture
async def temp_provider_id(pool):  # noqa: F811 — pytest fixture injection
    ids: list[str] = []

    async def _make(available_models: list) -> str:
        provider_id = await _insert_provider(pool, available_models)
        ids.append(provider_id)
        return provider_id

    yield _make
    async with pool.acquire() as conn:
        for provider_id in ids:
            await conn.execute("DELETE FROM providers WHERE id = $1", provider_id)


@pytest.mark.asyncio
async def test_migration_converts_bare_string_entries_to_id_objects(pool, temp_provider_id):
    provider_id = await temp_provider_id(["google/gemma-4-e4b", "qwen/qwen3.6-35b-a3b"])
    await _run_migration(pool)
    assert await _read_available_models(pool, provider_id) == [
        {"id": "google/gemma-4-e4b"},
        {"id": "qwen/qwen3.6-35b-a3b"},
    ]


@pytest.mark.asyncio
async def test_migration_preserves_existing_context_window_on_object_entries(pool, temp_provider_id):
    # Simulates a row that already went through 035 (or was operator-entered)
    # with a context_window set — the migration must not clobber it.
    entry = {"id": "qwen/qwen3.6-35b-a3b", "context_window": 262144}
    provider_id = await temp_provider_id([entry])
    await _run_migration(pool)
    assert await _read_available_models(pool, provider_id) == [entry]


@pytest.mark.asyncio
async def test_migration_leaves_empty_array_untouched(pool, temp_provider_id):
    provider_id = await temp_provider_id([])
    await _run_migration(pool)
    assert await _read_available_models(pool, provider_id) == []
