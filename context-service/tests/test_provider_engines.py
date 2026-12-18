"""Provider `engines` blocks (design D3, 4.3): upsert validation, mapping, migration 058, seed."""
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.implementations.mappers import row_to_provider
from src.routers.providers import router
from src.seed_providers import BUILT_IN_PROVIDER_SEEDS, seed_providers

SRC = Path(__file__).parents[1] / "src"
MIGRATION = (Path(__file__).parents[1] / "migrations" / "058_provider_engines.sql").read_text()
VENDOR_WORDS = re.compile(r"claude|anthropic|openai|gemini|codex", re.IGNORECASE)
BODY = {"display_name": "Local", "agent_provider": "fam", "available_models": []}
CLI = {"cli": {"env_vars": {"PI_MODEL": "v"}, "bin": "tool"}}


class _CapturingRepo:
    def __init__(self):
        self.upserts = []

    async def upsert_provider(self, id, data):
        self.upserts.append(data)

    async def get_provider(self, id):
        return {"id": id, "display_name": "Local", "agent_provider": "fam", "base_url": None, "env_vars": "{}",
                "available_models": "[]", "engines": '{"cli": {"env_vars": {}, "bin": "tool"}}',
                "is_default": False, "is_active": True, "created_at": None, "updated_at": None}


@pytest.fixture
def client_and_repo():
    app = FastAPI()
    app.include_router(router)
    app.state.provider_repo = repo = _CapturingRepo()
    return TestClient(app), repo


def test_a_cli_block_without_bin_is_refused_at_upsert(client_and_repo):
    client, repo = client_and_repo
    res = client.put("/providers/p", json={**BODY, "engines": {"cli": {"env_vars": {}}}})
    assert res.status_code == 422 and "engines.cli.bin" in res.text
    assert repo.upserts == []


def test_an_unknown_engine_id_is_refused_at_upsert(client_and_repo):
    client, _ = client_and_repo
    assert client.put("/providers/p", json={**BODY, "engines": {"x": {}}}).status_code == 422


def test_a_valid_engines_map_is_stored_and_returned(client_and_repo):
    client, repo = client_and_repo
    res = client.put("/providers/p", json={**BODY, "engines": CLI})
    assert res.status_code == 200
    assert repo.upserts[0]["engines"] == CLI
    assert res.json()["engines"] == {"cli": {"env_vars": {}, "bin": "tool"}}


def test_an_upsert_that_omits_engines_tells_the_repository_to_leave_them_alone(client_and_repo):
    client, repo = client_and_repo
    client.put("/providers/p", json=BODY)
    assert repo.upserts[0]["engines"] is None


def test_the_mapper_reads_engines_as_json_text_or_a_dict():
    row = {"id": "p", "display_name": "P", "agent_provider": "f", "base_url": None, "env_vars": {},
           "available_models": [], "is_default": False, "is_active": True, "created_at": None, "updated_at": None}
    assert row_to_provider({**row, "engines": '{"pi": {}}'}).engines == {"pi": {}}
    assert row_to_provider({**row, "engines": {"pi": {}}}).engines == {"pi": {}}


def test_migration_adds_the_column_and_backfills_both_row_kinds_behind_an_unset_guard():
    assert "ADD COLUMN IF NOT EXISTS engines JSONB NOT NULL DEFAULT '{}'::jsonb" in MIGRATION
    updates = re.findall(r"UPDATE providers\s+SET engines = (.*?);", MIGRATION, re.DOTALL)
    assert len(updates) == 2
    assert all("WHERE engines = '{}'::jsonb" in u for u in updates)
    cli, pi = updates
    assert "'cli'" in cli and "'bin'" in cli and "IN ('claude_code', 'claude-code')" in cli
    assert "'pi'" in pi and "'provider_family', agent_provider" in pi and "NOT IN ('claude_code', 'claude-code')" in pi


def test_migration_ships_the_built_in_cli_row_without_touching_an_operators_row():
    assert "INSERT INTO providers" in MIGRATION and "ON CONFLICT (id) DO UPDATE" in MIGRATION
    guard = MIGRATION.split("DO UPDATE", 1)[1].split(";", 1)[0]
    assert "providers.base_url IS NULL" in guard and "providers.env_vars = '{}'::jsonb" in guard


def test_migration_orders_the_row_insert_before_the_backfill_so_the_new_row_is_backfilled():
    assert MIGRATION.index("INSERT INTO providers") < MIGRATION.index("UPDATE providers")


@pytest.mark.parametrize("path", ["seed_providers.py", "implementations/provider_repository.py"])
def test_provider_seed_code_names_no_vendor(path):
    assert not VENDOR_WORDS.search((SRC / path).read_text())


@pytest.mark.asyncio
async def test_seeding_inserts_nothing_when_no_built_in_is_declared():
    class _Repo:
        async def seed_provider(self, id, data):
            raise AssertionError("no built-in provider is declared in code")

    assert BUILT_IN_PROVIDER_SEEDS == {}
    assert await seed_providers(_Repo()) is False


class _Conn:
    def __init__(self):
        self.executed = []

    async def execute(self, sql, *args):
        self.executed.append((sql, args))


class _Pool:
    def __init__(self):
        self.conn = _Conn()

    def acquire(self):
        pool = self

        class _Ctx:
            async def __aenter__(self):
                return pool.conn

            async def __aexit__(self, *exc):
                return False

        return _Ctx()


@pytest.mark.asyncio
@pytest.mark.parametrize("engines, bound", [(CLI, '{"cli": {"env_vars": {"PI_MODEL": "v"}, "bin": "tool"}}'), (None, None)])
async def test_upsert_binds_engines_and_keeps_stored_ones_when_omitted(engines, bound):
    from src.implementations.provider_repository import PostgresProviderRepository

    pool = _Pool()
    await PostgresProviderRepository(pool).upsert_provider("p", {**BODY, "engines": engines})
    sql, args = pool.conn.executed[-1]
    assert args[-1] == bound
    assert "engines          = COALESCE($9::jsonb, providers.engines)" in sql
