"""Migration 061 enforces the write-time allowlist too, so a legacy literal cannot outlive the migration.

Violation prevented: Silent Fallback. The API refuses a plain value on an unlisted key; if 061 only knew
credential-shaped names, `{"CUSTOM_VAR": "correct-horse"}` would pass the boot guard and keep being
copied into every pin closure while the commit message promised a structural store.
"""
import asyncpg
import pytest

from tests.test_secret_migrations import _plant_provider, _sql, conn  # noqa: F401  (conn is a fixture)


@pytest.mark.asyncio
@pytest.mark.parametrize("key,value", [("PI_FOO", "hunter2hunter2"), ("CUSTOM_VAR", "correct-horse")])
async def test_061_refuses_a_plain_value_on_an_unlisted_key_without_naming_the_value(conn, key, value):  # noqa: F811
    await _plant_provider(conn, "legacy", env={key: value})

    with pytest.raises(asyncpg.RaiseError) as refusal:
        await conn.execute(_sql("061"))

    assert f"provider/legacy {key}" in str(refusal.value)
    assert value not in str(refusal.value)


@pytest.mark.asyncio
async def test_061_passes_a_plain_value_on_a_listed_key(conn):  # noqa: F811
    await _plant_provider(conn, "listed", env={"PI_MODEL": "some-model", "LLM_BASE_URL": "http://llama:8080/v1"})

    await conn.execute(_sql("061"))
