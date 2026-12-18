"""Migration 040 repoints classify_pr's catalog default off google/gemma-4-e4b.

Tracker #35 repointed classify_pr's catalog default at google/gemma-4-e4b
while coder/quality/test_writer/reviewer stayed on qwen/qwen3.6-35b-a3b. The
local-llama host holds exactly one model resident and evicts it on any switch
(tracker #77), so the two catalog defaults meant every classify_pr <->
coder/reviewer/test_writer handoff thrashed the host. This migration fixes
already-provisioned databases fix-forward; fresh installs no longer carry a
model binding on catalog nodes at all (see
tests/test_seed_catalog.py::test_seed_nodes_declare_no_model_prompt_or_tool_binding).

The migration file's SQL is executed directly (not via _apply_migrations),
mirroring test_migration_035_provider_model_context_window.py: the ledger
records this file exactly once per database, so a second pytest run in the
same suite would find it already applied and skip it, leaving a freshly
dirtied row unconverted. classify_pr is a named seed row, not a throwaway one
(same shape as the local-llama provider row in test_migration_ledger.py), so
the test snapshots and restores its `defaults` in a finally block rather than
deleting it.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import pytest_asyncio

from tests.test_migration_ledger import pool as pool  # shared fixture

_MIGRATION_SQL = (
    Path(__file__).parent.parent / "migrations" / "040_classify_pr_single_model.sql"
).read_text()


async def _run_migration(pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_MIGRATION_SQL)


async def _read_defaults(pool) -> dict | None:
    async with pool.acquire() as conn:
        raw = await conn.fetchval(
            "SELECT defaults FROM catalog_nodes WHERE name = 'classify_pr'"
        )
    if raw is None:
        return None
    return json.loads(raw) if isinstance(raw, str) else raw


async def _set_defaults(pool, defaults: dict) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE catalog_nodes SET defaults = $1::jsonb WHERE name = 'classify_pr'",
            json.dumps(defaults),
        )


@pytest_asyncio.fixture
async def classify_pr_defaults_guard(pool):  # noqa: F811 — pytest fixture injection
    # The action has since been renamed, so a current database no longer seeds this row.
    # The migration still runs on older installs that have it.
    async with pool.acquire() as conn:
        created = await conn.fetchval(
            "INSERT INTO catalog_nodes (id, name, version, node_type, defaults) "
            "VALUES (gen_random_uuid(), 'classify_pr', 1, 'evaluator', '{}'::jsonb) ON CONFLICT DO NOTHING RETURNING id"
        )
    original = await _read_defaults(pool)
    yield original
    await _set_defaults(pool, original)
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM catalog_nodes WHERE id = $1", created)  # no row when it was already there


@pytest.mark.asyncio
async def test_migration_repoints_gemma_4e4b_back_to_the_shared_model(pool, classify_pr_defaults_guard):
    drifted = {**classify_pr_defaults_guard, "model": "google/gemma-4-e4b", "provider_id": "local-llama"}
    await _set_defaults(pool, drifted)

    await _run_migration(pool)

    defaults = await _read_defaults(pool)
    assert defaults["model"] == "qwen/qwen3.6-35b-a3b"
    assert defaults["provider_id"] == "local-llama"


@pytest.mark.asyncio
async def test_migration_leaves_a_non_gemma_model_untouched(pool, classify_pr_defaults_guard):
    # Guards against the migration clobbering a deliberate operator choice
    # that isn't the specific bad value it exists to fix-forward.
    operator_choice = {**classify_pr_defaults_guard, "model": "operator-chosen/model", "provider_id": "local-lm"}
    await _set_defaults(pool, operator_choice)

    await _run_migration(pool)

    defaults = await _read_defaults(pool)
    assert defaults["model"] == "operator-chosen/model"
    assert defaults["provider_id"] == "local-lm"
