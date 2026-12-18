"""`--pin-literals adopt`: a key only a pin holds is exported first, then the pin is pointed at a reference."""
from __future__ import annotations

import io
import logging

import pytest
import pytest_asyncio

from src.tools import export_stored_secrets as tool
from tests.export_support import OTHER, SENTINEL, plant, plant_pin, pin_env, rolled_back_conn, run


@pytest_asyncio.fixture
async def conn():
    async with rolled_back_conn() as connection:
        yield connection


@pytest.mark.asyncio
async def test_adopting_a_pin_only_literal_exports_it_and_rewrites_the_pin(conn, caplog):
    await plant(conn, env={"A": "1"}, headers={})
    await plant_pin(conn, OTHER)
    with caplog.at_level(logging.DEBUG):
        count, out, err = await run(conn, pins=tool.PinLiterals.ADOPT)
    assert count == 1 and f"HOSTED_MODEL_API_KEY={OTHER}" in out.splitlines()
    assert await pin_env(conn) == {"MODEL_API_KEY": "secret://hosted_model_api_key"}
    assert "NOT exported" not in err and OTHER not in err and OTHER not in caplog.text
    assert "pin" in err and "hosted_model_api_key" in err


@pytest.mark.asyncio
async def test_adopting_keeps_a_pins_old_key_under_its_own_name_beside_the_current_one(conn):
    await plant(conn, headers={})
    await plant_pin(conn, OTHER)
    _, out, _ = await run(conn, pins=tool.PinLiterals.ADOPT)
    lines = out.splitlines()
    assert f"HOSTED_MODEL_API_KEY={SENTINEL}" in lines
    pinned = (await pin_env(conn))["MODEL_API_KEY"]
    assert pinned != "secret://hosted_model_api_key" and pinned.startswith("secret://hosted_model_api_key_")
    assert f"{pinned.removeprefix('secret://').upper()}={OTHER}" in lines


@pytest.mark.asyncio
async def test_after_adopting_migration_061_has_nothing_left_to_refuse(conn):
    # 061 also refuses a plain value on an unlisted key, so the unrelated row must sit on a listed one.
    await plant(conn, env={"PI_MODEL": "some-model"}, headers={})
    await plant_pin(conn, OTHER)
    await run(conn, pins=tool.PinLiterals.ADOPT)
    await conn.execute(tool._migration_sql("061"))
    assert (await run(conn, pins=tool.PinLiterals.ADOPT))[0] == 0


@pytest.mark.asyncio
async def test_reporting_alone_never_touches_a_pin(conn):
    await plant(conn, env={"A": "1"}, headers={})
    await plant_pin(conn, OTHER)
    _, out, _ = await run(conn)
    assert out == "" and await pin_env(conn) == {"MODEL_API_KEY": OTHER}


@pytest.mark.asyncio
async def test_a_failed_write_while_adopting_leaves_the_pin_as_it_was(conn):
    await plant(conn, env={"A": "1"}, headers={})
    await plant_pin(conn, OTHER)

    class BrokenPipe(io.StringIO):
        def write(self, _):
            raise BrokenPipeError

    with pytest.raises(BrokenPipeError):
        await tool.export_stored_secrets(conn, BrokenPipe(), io.StringIO(), pins=tool.PinLiterals.ADOPT)
    assert await pin_env(conn) == {"MODEL_API_KEY": OTHER}
