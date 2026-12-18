"""pi stages the submit server through the same function as the CLI backend, under the toolchain's home."""

from __future__ import annotations

import json
import subprocess
from unittest.mock import patch

import pytest

from factory.agents.backends import _pi_workspace, pi
from factory.tests._engine_toolchains import PI_TOOLCHAIN
from factory.engines.submit_staging import SUBMIT_SERVER_NAME
from factory.engines.types import EngineToolchain, OutputContract

SCHEMA = {"type": "object", "required": ["status"], "properties": {"status": {"type": "string"}}}
OUTPUT = OutputContract(submit_tool="submit_x", output_file="/workspace/repo/out.json", description="d", schema=SCHEMA)
ENV = {"OPENAI_API_KEY": "k"}
OK = subprocess.CompletedProcess([], 0, "", "")


def _stage_in_container(toolchain, **kwargs):
    writes: dict[str, str] = {}
    execs: list[list[str]] = []
    with patch.object(_pi_workspace.agent_workspace, "write_sandbox_file", side_effect=lambda cid, p, c: writes.__setitem__(p, c)), \
         patch.object(_pi_workspace.agent_workspace, "exec_in_sandbox", side_effect=lambda cid, cmd, cwd=None, timeout=None: execs.append(cmd) or OK):
        files = pi._write_pi_config("cid", "/ignored", ENV, toolchain, **kwargs)
    return files, writes, execs


def test_the_submit_server_lands_in_mcp_json_with_the_contract_schema_and_is_tracked_for_removal():
    toolchain = EngineToolchain("1", "/opt/agenthome", "/opt/agenthome/a")
    files, writes, _ = _stage_in_container(toolchain, submit=OUTPUT)
    entry = json.loads(writes["/workspace/repo/.pi/mcp.json"])["mcpServers"][SUBMIT_SERVER_NAME]
    assert json.loads(entry["env"]["FACTORY_SUBMIT_SCHEMA_JSON"])["properties"] == SCHEMA["properties"]
    script = entry["args"][0]
    assert script.startswith("/opt/agenthome/") and script in files.sandbox_paths and script in writes


def test_the_cache_is_warmed_for_the_staged_server_so_the_first_turn_has_the_tool():
    _, _, execs = _stage_in_container(EngineToolchain("1", "/opt/agenthome", "/x"), submit=OUTPUT)
    warm = next(cmd for cmd in execs if "/warm_mcp_cache.py" in cmd)
    assert warm[warm.index("--cache") + 1] == "/opt/agenthome/.pi/agent/mcp-cache.json"
    assert warm[warm.index("--mcp-json") + 1] == "/workspace/repo/.pi/mcp.json"


def test_a_failed_cache_warm_stops_the_run_instead_of_launching_without_the_tool():
    def fail_warm(cid, cmd, cwd=None, timeout=None):
        return subprocess.CompletedProcess(cmd, 1 if "/warm_mcp_cache.py" in cmd else 0, "", "no tools")
    with patch.object(_pi_workspace.agent_workspace, "write_sandbox_file"), \
         patch.object(_pi_workspace.agent_workspace, "exec_in_sandbox", side_effect=fail_warm):
        with pytest.raises(RuntimeError, match="no tools"):
            pi._write_pi_config("cid", "/ignored", ENV, PI_TOOLCHAIN, submit=OUTPUT)


def test_a_schema_the_server_cannot_enforce_stops_pi_before_any_file_is_written():
    bad = OutputContract("submit_x", "/o.json", None, {"type": "object", "properties": {"x": {"pattern": "a"}}})
    with patch.object(_pi_workspace.agent_workspace, "write_sandbox_file") as write, \
         patch.object(_pi_workspace.agent_workspace, "exec_in_sandbox", return_value=OK):
        with pytest.raises(RuntimeError, match="pattern"):
            pi._write_pi_config("cid", "/ignored", ENV, PI_TOOLCHAIN, submit=bad)
    write.assert_not_called()


def test_agent_home_comes_from_the_toolchain_not_a_literal():
    _, writes, _ = _stage_in_container(EngineToolchain("1", "/srv/agent", "/srv/agent/a"))
    assert not writes or all(not p.startswith("/sbx/home") for p in writes)
    assert pi._agent_home("cid", "/w", EngineToolchain("1", "/srv/agent", "/x")) == "/srv/agent"
    assert pi._agent_home(None, "/w", EngineToolchain("1", "/srv/agent", "/x")) == "/w"


def test_pi_is_told_to_finish_with_the_submit_tool():
    """The deleted per-agent extensions carried this instruction; the CLI engine appends the same one."""
    from factory.agents.backends.pi import with_submit_hint
    from factory.engines.types import OutputContract

    prompt = with_submit_hint("Be careful.", OutputContract(submit_tool="submit_coder_report", output_file="o.json"))
    assert prompt.startswith("Be careful.") and "`submit_coder_report`" in prompt
    assert with_submit_hint("Be careful.", None) == "Be careful."
