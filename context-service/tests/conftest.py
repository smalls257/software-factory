"""Shared fixtures for context-service tests.

Repository tests write and delete real rows, so the suite picks a test server and refuses
the port the running stack uses (see `choose_test_database`). Within that database, throwaway
rows use a `test-%`-style name and clean themselves up in autouse fixtures.

Rows that are not throwaway-named, such as the provider registry, cannot just be deleted. A
test that changes one and forgets to restore it breaks later tests far from the cause.
The guard below closes that hole for every test in this package: it
fails loudly, naming the row, instead of letting corruption pass silently.
"""
import os
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
import pytest
import pytest_asyncio

# Two tests here (test_loop_repository, test_pin_repository) assert that
# loop_repository.canonical_json still agrees byte-for-byte with the original in
# factory/composition/agent_derivation.py. That copy is deliberate: factory/ is
# excluded from context-service's Docker build context, so the service cannot
# import it at runtime — which is exactly why the two canonicalizations need an
# automated guard against drifting apart.
#
# The guard needs both surfaces importable. Running from the repo root puts
# `factory` on sys.path incidentally; CI runs pytest with working-directory
# context-service (.github/workflows/ci.yml), where it is not — and the parity
# tests fail at collection, taking the whole job with them. This makes the repo
# root importable for the test tree only. Production code importing `factory`
# from this service remains wrong and unsupported by the container image.
_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

TEST_DB_URL = "postgresql://postgres:postgres@127.0.0.1:55433/context_service_test"
# The compose stack publishes the live database on this port. Only CI has a throwaway one there.
LIVE_DB_PORT = 5432


def choose_test_database(env) -> str:
    """These tests write and delete rows, so they must never reach the stack's own database."""
    url = env.get("TEST_POSTGRES_URL") or env.get("POSTGRES_URL") or TEST_DB_URL
    if (urlsplit(url).port or LIVE_DB_PORT) == LIVE_DB_PORT and not env.get("CI"):
        pytest.exit(f"refusing to run: port {LIVE_DB_PORT} is the live database. Set TEST_POSTGRES_URL to a test server.", 4)
    return url


# Set for every test module: several read one variable or the other, with the live port as their default.
DB_URL = os.environ["POSTGRES_URL"] = os.environ["TEST_POSTGRES_URL"] = choose_test_database(os.environ)

# Rows the running system reads directly at agent-subprocess-launch time.
# Any test that mutates one of these must restore it before returning.
PROTECTED_PROVIDER_IDS = ("local-llama", "claude-code")


@pytest_asyncio.fixture
async def _protected_row_guard_pool():
    # Function-scoped, matching every other DB fixture in this package: this
    # suite's pytest-asyncio config hands each test its own event loop, and a
    # session-scoped asyncpg pool bound to a different loop breaks on reuse.
    try:
        pool = await asyncpg.create_pool(DB_URL, min_size=1, max_size=2)
    except (OSError, asyncpg.PostgresError) as exc:
        # No DB reachable for this test run — nothing to guard. Loud, not
        # swallowed: DB-backed test files will fail their own connection
        # attempts moments later with the same underlying error.
        print(f"[guard_protected_provider_rows] no DB reachable, guard disabled: {exc}")
        yield None
        return
    yield pool
    await pool.close()


async def _snapshot_protected_providers(pool: asyncpg.Pool) -> dict:
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, base_url, env_vars FROM providers WHERE id = ANY($1::text[])",
            list(PROTECTED_PROVIDER_IDS),
        )
    return {row["id"]: (row["base_url"], row["env_vars"]) for row in rows}


@pytest_asyncio.fixture(autouse=True)
async def guard_protected_provider_rows(_protected_row_guard_pool):
    """Fail the test session loudly if any test leaves a protected provider
    row mutated — regardless of which test caused it."""
    pool = _protected_row_guard_pool
    if pool is None:
        yield
        return

    try:
        before = await _snapshot_protected_providers(pool)
    except asyncpg.PostgresError:
        # providers table doesn't exist yet (pre-migration test files) —
        # nothing to protect until a migration creates it.
        yield
        return

    yield

    after = await _snapshot_protected_providers(pool)
    changed = [provider_id for provider_id, value in before.items() if after.get(provider_id) != value]
    assert not changed, (
        f"test left protected provider row(s) mutated and unrestored: {changed}. "
        "Snapshot the original value before mutating and restore it in a "
        "finally/teardown — a passing assertion must never leave the "
        "provider registry the running pipeline reads pointed at throwaway "
        "test data."
    )


# ---------------------------------------------------------------------------
# Migration-test schema isolation.
#
# The composition-core migration test files (042_agents_registry,
# 044_loops_registry, 045_pins) each apply their migration's raw SQL to this
# same persistent database before asserting on it. The DDL is
# `CREATE TABLE IF NOT EXISTS`, so once a table exists from an earlier good
# apply, every later run's "apply migration" step is a no-op — the tests then
# assert against whatever schema happened to survive in the database, not
# against what the committed .sql file produces. A migration edited to drop a
# constraint (e.g. UNIQUE (content_hash)) passes every test as long as an
# old, still-correct table is sitting there from a prior run.
#
# A first version of this fixture "fixed" that by dropping and recreating
# `agents`/`loops`/`loop_versions`/`pins` directly in `public`. That destroyed
# four real pipeline-agent rows a concurrent agent had seeded during slice 2's
# live verification — recoverable that time only because the registry is
# derived from recipes and catalog rows elsewhere. The blast radius, not the
# diagnosis, was the defect: any fixture that drops real tables in the shared
# schema is one seeded table away from destroying something nothing else can
# reconstruct.
#
# The fix below never touches `public`. Each test gets its own Postgres
# schema, created empty and dropped at teardown; the migration SQL and every
# assertion run through a pool whose connections are pinned to that schema via
# search_path. `CREATE TABLE IF NOT EXISTS` is guaranteed to actually create,
# because nothing named `agents`/`loops`/`pins` has ever existed in a
# brand-new schema — and nothing outside that schema is ever dropped,
# truncated, or altered, so no concurrent agent's data and no real registry
# row is at risk regardless of what tables future migrations under test add.
@pytest_asyncio.fixture
async def migration_schema_pool():
    """Yield an asyncpg pool whose connections resolve unqualified table
    names into a schema unique to this test, then drop that schema.

    Schema name includes both the OS pid and a uuid4: pid alone can collide
    across parallel pytest-xdist workers that fork before uuid4 reseeds its
    generator; uuid4 alone gives a human debugging a schema left behind by a
    crashed run nothing to connect it back to a process.

    search_path is set to the throwaway schema ALONE — deliberately not
    "schema_name, public". An earlier version of this fixture appended
    public so gen_random_uuid() (assumed to need pgcrypto there) would
    resolve, and that broke isolation completely: Postgres's "does this
    relation already exist" check for CREATE TABLE IF NOT EXISTS walks the
    *entire* search_path, not just the schema the table would be created
    into. With public second on the path, `CREATE TABLE IF NOT EXISTS pins`
    found the real public.pins from a previous run, treated it as already
    existing, no-opped, and every later unqualified `INSERT INTO pins`
    resolved to public.pins too — writing test rows straight into the real
    table this fixture exists to protect. On Postgres 16 gen_random_uuid()
    is a pg_catalog builtin, and pg_catalog is implicitly searched first
    regardless of search_path, so public was never actually needed for it.
    Leaving public off the path is what makes CREATE TABLE IF NOT EXISTS
    genuinely see this schema as empty.

    Teardown does not catch: if DROP SCHEMA ... CASCADE fails, the test run
    must show that failure rather than silently leaving orphaned schema
    behind and reporting success. A fixture that swallowed its own cleanup
    failure would repeat, one level up, the exact "proceed against unknown
    state" mistake this whole mechanism exists to close.
    """
    schema_name = f"test_migration_{os.getpid()}_{uuid.uuid4().hex[:8]}"

    bootstrap_conn = await asyncpg.connect(DB_URL)
    try:
        await bootstrap_conn.execute(f'CREATE SCHEMA "{schema_name}"')
    finally:
        await bootstrap_conn.close()

    async def _pin_search_path(conn: asyncpg.Connection) -> None:
        await conn.execute(f'SET search_path TO "{schema_name}"')

    # Both `init` (runs once, when the pool opens a new physical connection)
    # AND `reset` (runs every time a connection is released back to the
    # pool) must pin search_path. asyncpg's default reset behavior between
    # acquires is `RESET ALL`, which silently wipes any SET search_path back
    # to the server default (`public`) — discovered the hard way here: the
    # first statement executed against a freshly opened connection landed in
    # the throwaway schema as expected, but the very next acquire of that
    # same connection (after one release-and-reacquire cycle) was back on
    # `public`, so half a migration's DDL, or a later assertion query, could
    # silently execute against the real shared tables again. Passing the
    # same pin as `reset` closes that gap.
    pool = await asyncpg.create_pool(DB_URL, init=_pin_search_path, reset=_pin_search_path)
    try:
        yield pool
    finally:
        await pool.close()
        cleanup_conn = await asyncpg.connect(DB_URL)
        try:
            await cleanup_conn.execute(f'DROP SCHEMA "{schema_name}" CASCADE')
        finally:
            await cleanup_conn.close()
