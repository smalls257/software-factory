"""A CLI launch records what it was given, so a submit tool that never arrived is visible in the log."""

from __future__ import annotations

import json
import logging

from factory.agents.backends._cli_stream import CliStreamAccumulator

_LOGGER = "factory.agents.backends._cli_stream"


def _init(tools: list[str], servers: list[dict]) -> str:
    return json.dumps({"type": "system", "subtype": "init", "tools": tools, "mcp_servers": servers}) + "\n"


def test_a_launch_without_the_submit_tool_warns_with_the_server_status(caplog):
    caplog.set_level(logging.INFO, logger=_LOGGER)
    CliStreamAccumulator().feed_line(_init(["Read", "Bash"], [{"name": "factory_submit", "status": "pending"}]))
    [record] = [r for r in caplog.records if "CLI launch offered" in r.getMessage()]
    assert record.levelno == logging.WARNING
    assert "submit_tool=False" in record.getMessage() and "'factory_submit': 'pending'" in record.getMessage()


def test_a_launch_with_the_submit_tool_is_recorded_quietly(caplog):
    caplog.set_level(logging.INFO, logger=_LOGGER)
    CliStreamAccumulator().feed_line(_init(["Read", "mcp__factory_submit__submit_coder_report"],
                                           [{"name": "factory_submit", "status": "connected"}]))
    [record] = [r for r in caplog.records if "CLI launch offered" in r.getMessage()]
    assert record.levelno == logging.INFO and "submit_tool=True" in record.getMessage()


def test_a_launch_that_never_staged_a_submit_server_is_not_a_warning(caplog):
    caplog.set_level(logging.INFO, logger=_LOGGER)
    CliStreamAccumulator().feed_line(_init(["Read"], []))
    [record] = [r for r in caplog.records if "CLI launch offered" in r.getMessage()]
    assert record.levelno == logging.INFO
