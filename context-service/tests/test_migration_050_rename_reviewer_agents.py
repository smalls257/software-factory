"""Migration 050: the renamed review agents must keep the model the operator chose."""
import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

SQL = (Path(__file__).parents[1] / "migrations" / "050_rename_reviewer_agents.sql").read_text()
NEW_ROLES = ["pull_request_reviewer", "pull_request_risk_scorer", "ticket_triager"]


@pytest_asyncio.fixture
async def conn():
    """Everything happens in one transaction that is rolled back."""
    connection = await asyncpg.connect(os.environ["TEST_POSTGRES_URL"])
    transaction = connection.transaction()
    await transaction.start()
    await connection.execute("DELETE FROM agent_scoring_profiles WHERE role = ANY($1)", [*NEW_ROLES, "reviewer"])
    yield connection
    await transaction.rollback()
    await connection.close()


async def _add_profile(conn, role, model):
    await conn.execute(
        "INSERT INTO agent_scoring_profiles (role, display_name, model, provider_id) VALUES ($1, $1, $2, "
        "(SELECT min(id) FROM providers))", role, model)


async def _models(conn):
    rows = await conn.fetch("SELECT role, model FROM agent_scoring_profiles WHERE role = ANY($1)", [*NEW_ROLES, "reviewer"])
    return {row["role"]: row["model"] for row in rows}


@pytest.mark.asyncio
async def test_every_new_name_gets_the_old_model_and_the_old_name_goes(conn):
    await _add_profile(conn, "reviewer", "operator/choice")

    await conn.execute(SQL)

    assert await _models(conn) == {role: "operator/choice" for role in NEW_ROLES}


@pytest.mark.asyncio
async def test_a_second_run_keeps_a_model_chosen_for_the_new_name(conn):
    await _add_profile(conn, "reviewer", "old/model")
    await _add_profile(conn, "pull_request_reviewer", "newer/choice")

    await conn.execute(SQL)
    await conn.execute(SQL)

    assert (await _models(conn))["pull_request_reviewer"] == "newer/choice"
