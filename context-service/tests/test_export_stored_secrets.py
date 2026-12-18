"""The one-time operator export: values go to stdout for the worker's secrets file, names go to stderr."""
from __future__ import annotations

import hashlib
import io
import json
import logging

import pytest
import pytest_asyncio

from src.tools import export_stored_secrets as tool
from tests.export_support import OTHER, SENTINEL, plant, plant_pin, rolled_back_conn, run


@pytest_asyncio.fixture
async def conn():
    async with rolled_back_conn() as connection:
        yield connection


@pytest.mark.asyncio
async def test_values_go_to_stdout_as_upper_name_lines_and_stderr_has_names_only(conn, caplog):
    await plant(conn)
    with caplog.at_level(logging.DEBUG):
        count, out, err = await run(conn)
    assert count == 2
    assert f"HOSTED_MODEL_API_KEY={SENTINEL}" in out.splitlines()
    assert f"MCP_TEST_GH_AUTHORIZATION={OTHER}" in out.splitlines()
    assert SENTINEL not in err and OTHER not in err and SENTINEL not in caplog.text and OTHER not in caplog.text
    assert "hosted_model_api_key" in err


@pytest.mark.asyncio
async def test_export_records_the_hash_and_rewrites_the_stored_value(conn):
    await plant(conn)
    await run(conn)
    row = await conn.fetchrow("SELECT secret_name, value_sha256 FROM secret_exports WHERE owner_id = 'hosted'")
    assert row["secret_name"] == "hosted_model_api_key" and row["value_sha256"] != hashlib.sha256(SENTINEL.encode()).hexdigest()
    env = json.loads(await conn.fetchval("SELECT env_vars FROM providers WHERE id = 'hosted'"))
    assert env == {"MODEL_API_KEY": "secret://hosted_model_api_key", "MODEL_HOST": "http://h"}


@pytest.mark.asyncio
async def test_a_second_run_exports_nothing(conn):
    await plant(conn)
    await run(conn)
    count, out, _ = await run(conn)
    assert count == 0 and out == ""


@pytest.mark.asyncio
async def test_rename_gives_a_clean_name_and_the_mapping_is_printed(conn):
    await plant(conn)
    _, out, err = await run(conn, renames={"provider/hosted/MODEL_API_KEY": "model_api_key"})
    assert f"MODEL_API_KEY={SENTINEL}" in out
    assert "provider/hosted/MODEL_API_KEY -> model_api_key" in err


@pytest.mark.asyncio
async def test_engine_block_literals_are_exported_too(conn):
    await plant(conn, env={"A": "1"}, headers={}, engines={"pi": {"env_vars": {"MODEL_API_KEY": SENTINEL}}})
    count, out, _ = await run(conn)
    assert count == 1 and f"HOSTED_PI_MODEL_API_KEY={SENTINEL}" in out


@pytest.mark.asyncio
async def test_placeholders_and_refs_are_not_exported(conn):
    await plant(conn, env={"MODEL_API_KEY": "local", "X_TOKEN": "secret://already"}, headers={})
    assert (await run(conn))[0] == 0


@pytest.mark.asyncio
async def test_a_rename_to_an_invalid_name_is_refused_before_anything_is_written(conn):
    await plant(conn)
    with pytest.raises(tool.ExportRefused):
        await run(conn, renames={"provider/hosted/MODEL_API_KEY": "bad-name"})
    assert SENTINEL in await conn.fetchval("SELECT env_vars::text FROM providers WHERE id = 'hosted'")


@pytest.mark.asyncio
async def test_a_failed_write_to_stdout_rolls_the_rewrite_back(conn):
    await plant(conn)

    class BrokenPipe(io.StringIO):
        def write(self, _):
            raise BrokenPipeError

    with pytest.raises(BrokenPipeError):
        await tool.export_stored_secrets(conn, BrokenPipe(), io.StringIO())
    assert SENTINEL in await conn.fetchval("SELECT env_vars::text FROM providers WHERE id = 'hosted'")


def test_values_with_spaces_or_newlines_are_quoted_so_one_line_is_one_secret():
    assert tool.env_line("K", "plain-value") == "K=plain-value"
    assert tool.env_line("K", "a b") == 'K="a b"'
    assert tool.env_line("K", "-----BEGIN\nKEY-----") == 'K="-----BEGIN\\nKEY-----"'


def test_main_refuses_a_terminal_so_values_never_reach_scrollback(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    assert tool.main([]) == 2
    assert "terminal" in capsys.readouterr().err


@pytest.mark.asyncio
async def test_a_pin_holding_a_value_no_stored_row_has_is_reported_by_name_only(conn):
    await plant(conn, env={"A": "1"}, headers={})
    closure = {"nodes": [{"kind": "agent", "config": {"resolved_provider": {
        "id": "hosted", "agent_provider": "hosted_engine", "env_vars": {"MODEL_API_KEY": OTHER}, "engines": {}}}}]}
    await conn.execute(
        "INSERT INTO pins (namespace, loop_version_id, bound_params, closure, content_hash) "
        "SELECT 'local', id, '{}'::jsonb, $1::jsonb, 'stale-pin-test' FROM loop_versions LIMIT 1", json.dumps(closure))
    _, _, err = await run(conn)
    assert "NOT exported: pin" in err and "provider/hosted/MODEL_API_KEY" in err and OTHER not in err


def test_the_pin_literals_flag_selects_the_mode(monkeypatch):
    seen = []

    async def fake_run(renames, pins):
        seen.append(pins)
        return 0

    monkeypatch.setattr(tool, "_run", fake_run)
    monkeypatch.setattr("sys.stdout.isatty", lambda: False, raising=False)
    assert tool.main([]) == 0 and tool.main(["--pin-literals", "adopt"]) == 0
    assert seen == [tool.PinLiterals.REPORT, tool.PinLiterals.ADOPT]


@pytest.mark.asyncio
async def test_the_report_tells_the_operator_how_to_clear_a_pin_only_literal(conn):
    await plant(conn, env={"A": "1"}, headers={})
    await plant_pin(conn, OTHER)
    assert "--pin-literals adopt" in (await run(conn))[2]


@pytest.mark.asyncio
async def test_the_ledger_digest_cannot_be_guessed_offline_and_differs_per_run(conn):
    # A plain sha256 of the value is guessable by anyone holding the database; the digest is keyed per run.
    await plant(conn)
    await run(conn)
    first = await conn.fetchval("SELECT value_sha256 FROM secret_exports WHERE owner_id = 'hosted'")
    assert first != hashlib.sha256(SENTINEL.encode()).hexdigest()
    await conn.execute("DELETE FROM secret_exports")
    await conn.execute("DELETE FROM providers WHERE id = 'hosted'; DELETE FROM mcp_servers WHERE name = 'test-gh'")
    await plant(conn)
    await run(conn)
    assert await conn.fetchval("SELECT value_sha256 FROM secret_exports WHERE owner_id = 'hosted'") != first


@pytest.mark.asyncio
async def test_a_flag_on_a_key_shaped_name_is_not_exported_as_a_secret(conn):
    from src.tools.stored_literals import registry_literals
    await conn.execute(
        "INSERT INTO providers (id, display_name, agent_provider, env_vars) VALUES ('flagged', 'F', 'claude_code', $1::jsonb)",
        json.dumps({"CLAUDE_CODE_USE_API_KEY": "1"}))
    assert [lit for lit in await registry_literals(conn) if lit.owner_id == "flagged"] == []
