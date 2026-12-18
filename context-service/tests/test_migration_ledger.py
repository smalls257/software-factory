import os
import uuid
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from src.main import _apply_migrations

DB_URL = os.getenv("POSTGRES_URL", "postgresql://postgres:postgres@localhost:5432/factory_orchestrator")


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DB_URL)
    yield p
    await p.close()


async def _applied_versions(pool) -> set[str]:
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT version FROM context_schema_migrations")
    return {r["version"] for r in rows}


@pytest.mark.asyncio
async def test_ledger_records_every_migration_file(pool):
    await _apply_migrations(pool)
    applied = await _applied_versions(pool)
    on_disk = {p.name for p in (Path(__file__).parent.parent / "migrations").glob("*.sql")}
    assert on_disk, "migrations dir should not be empty"
    assert on_disk.issubset(applied), f"unrecorded: {on_disk - applied}"


@pytest.mark.asyncio
async def test_second_boot_skips_and_does_not_revert_operator_edit(pool):
    await _apply_migrations(pool)
    # 'local-llama' is the specific row migration 034 targets — the idempotency
    # guard under test only means something against that exact row, so this
    # can't be redirected to a synthetic id. Instead we snapshot and restore
    # it, in a finally, so a passing (or failing) assertion never leaves the
    # row the running pipeline reads pointed at throwaway test data.
    async with pool.acquire() as conn:
        original = await conn.fetchrow(
            "SELECT base_url, env_vars FROM providers WHERE id = 'local-llama'"
        )
    assert original is not None, "seed migration 005 must have created local-llama"

    marker = f"http://operator-edit-{uuid.uuid4().hex[:8]}.example"
    try:
        # Simulate an operator/CLI edit that a re-run of 034 would clobber.
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE providers SET base_url = $1 WHERE id = 'local-llama'", marker
            )
        # Reboot the runner: with a real ledger it must SKIP every recorded migration.
        await _apply_migrations(pool)
        async with pool.acquire() as conn:
            survived = await conn.fetchval(
                "SELECT base_url FROM providers WHERE id = 'local-llama'"
            )
        assert survived == marker, "ledger must not re-run 034 and revert the operator edit"
    finally:
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE providers SET base_url = $1, env_vars = $2 WHERE id = 'local-llama'",
                original["base_url"],
                original["env_vars"],
            )
