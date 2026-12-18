"""Unit & contract tests for `CliBackend`, `role_submit_mcp.py`, and dynamic role dispatch.

Drives a real executable fake-CLI Python script that speaks `--output-format
stream-json` and exercises the real stdlib `role_submit_mcp.py` server over stdio
JSON-RPC 2.0 (`initialize` -> `tools/list` -> `tools/call`) with `$0.00` API spend.
"""

from __future__ import annotations

from factory.engines.types import EngineToolchain
from factory.result import Ok
from factory.tests._engine_toolchains import RUN_TOOLCHAINS
import glob
import json
import os
import stat
import sys
from pathlib import Path

import pytest

from factory.agent_backend import AgentBackend, should_use_cli_engine
from factory.agents.backends._cli_env import sanitize_cli_env
from factory.agents.backends.cli import CliBackend, run_cli_direct
from factory.agents.backends.pi import set_output_callback
from factory.cycle_provider_env import reject_missing_provider_env
from factory.generic_agent_runner import run_generic_agent
from factory.nodes._shared import require_model_config
from factory.provider_binding import _env_from_provider_dict
from factory.role_runner import run_role_with_schema
from factory.role_usage import capture_role_usage
from factory.schemas.coder_output import CoderOutput

_FAKE_CLAUDE_SCRIPT = """#!/usr/bin/env python3
import argparse, json, os, subprocess, sys

parser = argparse.ArgumentParser()
parser.add_argument("-p", dest="prompt", default="")
parser.add_argument("--output-format", default="stream-json")
parser.add_argument("--verbose", action="store_true")
parser.add_argument("--permission-mode", default="")
parser.add_argument("--max-turns", default="10")
parser.add_argument("--model", default="")
parser.add_argument("--mcp-config", default="")
parser.add_argument("--disallowedTools", default="")
parser.add_argument("--allowedTools", default="")
parser.add_argument("--append-system-prompt", default="")
parser.add_argument("--plugin-dir", action="append", default=[])
args, extra = parser.parse_known_args()

mode = os.environ.get("FAKE_CLAUDE_MODE", "coder_mcp")
record_path = os.environ.get("FAKE_CLAUDE_RECORD_FILE", "")
if record_path:
    mcp_payload = json.loads(open(args.mcp_config, encoding="utf-8").read()) if args.mcp_config and os.path.exists(args.mcp_config) else None
    with open(record_path, "w", encoding="utf-8") as fh:
        json.dump({
            "has_ambient_api_key": "ANTHROPIC_API_KEY" in os.environ,
            "ambient_api_key": os.environ.get("ANTHROPIC_API_KEY"),
            "sso_token": os.environ.get("ENTERPRISE_CLAUDE_SSO_USER"),
            "model": args.model,
            "permission_mode": args.permission_mode,
            "disallowed_tools": args.disallowedTools,
            "allowed_tools": args.allowedTools,
            "max_turns": args.max_turns,
            "mcp_config_path": args.mcp_config,
            "mcp_payload": mcp_payload,
            "plugin_dirs": args.plugin_dir,
        }, fh)

if mode == "auth_error":
    print(json.dumps({
        "type": "result", "subtype": "error_during_execution", "is_error": True,
        "result": "Not logged in. Please log in to authenticate via SSO.",
        "num_turns": 0, "usage": {"input_tokens": 0, "output_tokens": 0},
    }), flush=True)
    sys.exit(1)

if mode == "rate_limit":
    print(json.dumps({
        "type": "result", "subtype": "error_during_execution", "is_error": True,
        "result": "API Error: 429 Too Many Requests - rate_limit_error",
        "num_turns": 1, "usage": {"input_tokens": 50, "output_tokens": 0},
    }), flush=True)
    sys.exit(1)

print(json.dumps({"type": "system", "subtype": "init", "session_id": "fake-sess"}), flush=True)

tool_result_text = "ok"
is_tool_err = False
if args.mcp_config and os.path.exists(args.mcp_config):
    cfg = json.loads(open(args.mcp_config, encoding="utf-8").read())
    submit_srv = (cfg.get("mcpServers") or {}).get("factory_submit")
    if submit_srv:
        srv_env = {**os.environ, **(submit_srv.get("env") or {})}
        proc = subprocess.Popen(
            [submit_srv["command"], *(submit_srv.get("args") or [])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=srv_env,
        )
        def rpc(msg):
            proc.stdin.write(json.dumps(msg) + "\\n")
            proc.stdin.flush()
            if "id" not in msg:
                return None
            return json.loads(proc.stdout.readline())

        init_res = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
        assert init_res["result"]["serverInfo"]["name"] == "factory-role-submit"
        rpc({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        tools_res = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tool_name = tools_res["result"]["tools"][0]["name"]

        bad_res = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": tool_name, "arguments": {}}})
        assert bad_res["result"]["isError"] is True

        good_args = {"status": "done", "summary": "Implemented feature via CLI SSO", "files_changed": ["src/app.py"]}
        call_res = rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": tool_name, "arguments": good_args}})
        tool_result_text = call_res["result"]["content"][0]["text"]
        is_tool_err = bool(call_res["result"].get("isError"))
        proc.stdin.close()
        proc.wait(timeout=5)

print(json.dumps({
    "type": "assistant",
    "message": {
        "content": [
            {"type": "text", "text": "Inspecting repository and submitting report."},
            {"type": "tool_use", "id": "toolu_01", "name": "submit_coder_report", "input": {"status": "done"}},
        ],
    },
}), flush=True)
print(json.dumps({
    "type": "user",
    "message": {
        "content": [
            {"type": "tool_result", "tool_use_id": "toolu_01", "content": tool_result_text, "is_error": is_tool_err},
        ],
    },
}), flush=True)
print(json.dumps({
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "Inspecting repository and submitting report.",
    "num_turns": 2,
    "usage": {
        "input_tokens": 120,
        "cache_creation_input_tokens": 30,
        "cache_read_input_tokens": 50,
        "output_tokens": 40,
    },
}), flush=True)
"""


@pytest.fixture
def fake_engine_bin(tmp_path: Path) -> Path:
    script = tmp_path / "fake-cli"
    script.write_text(_FAKE_CLAUDE_SCRIPT, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


@pytest.fixture(autouse=True)
def _coder_shaped_recipe(monkeypatch):
    """The recipe path still runs the risk scorer; a coder-shaped role, kept as a fixture since the
    coder recipe node was removed, exercises it with a submit tool and a structured report."""
    from factory import role_runner
    from factory.agents.backends import pi
    fixtures = Path(__file__).parent / "fixtures" / "recipe_path"
    monkeypatch.setattr(role_runner, "_ROLES_DIR", fixtures / "roles")
    monkeypatch.setattr(pi, "_HOST_RECIPES_DIR", str(fixtures / "recipes"))


def test_cli_backend_satisfies_agent_backend_protocol():
    assert isinstance(CliBackend(), AgentBackend)


def test_role_runner_executes_the_cli_engine_with_mcp_submit_and_strips_the_ambient_key(
    tmp_path: Path, fake_engine_bin: Path,
):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    record_file = tmp_path / "recorded.json"
    streamed_events: list[dict] = []
    set_output_callback(streamed_events.append)

    before_tmp = set(glob.glob("/tmp/.factory_*"))
    env = {
        "PATH": os.environ.get("PATH", ""),
        "FACTORY_ISOLATION": "none",
        "FACTORY_ENGINE_BIN": str(fake_engine_bin),
        "FACTORY_ENGINE": "cli",
        "PI_MODEL": "sonnet",
        "FACTORY_AUTH_MODE": "ambient_sso",
        "ANTHROPIC_API_KEY": "sk-ant-stale-worker-key-must-be-stripped",
        "ENTERPRISE_CLAUDE_SSO_USER": "dev@enterprise.example.com",
        "FAKE_CLAUDE_RECORD_FILE": str(record_file),
        "FACTORY_MCP_SERVERS_JSON": json.dumps({
            "org_docs": {"transport": "stdio", "command": sys.executable, "args": ["-c", "pass"]},
        }),
    }

    try:
        with capture_role_usage() as usage:
            output = run_role_with_schema(
                "coder",
                {"workspace": str(workspace), "task": "Add SSO feature", "agents_md": ""},
                CoderOutput,
                workspace=str(workspace),
                env=env,
            )
    finally:
        set_output_callback(None)

    assert output.status == "done"
    assert output.summary == "Implemented feature via CLI SSO"
    assert output.files_changed == ["src/app.py"]
    assert usage["total_tokens"] == 190
    assert usage["total_turns"] == 2

    recorded = json.loads(record_file.read_text(encoding="utf-8"))
    assert recorded["has_ambient_api_key"] is False
    assert recorded["sso_token"] == "dev@enterprise.example.com"
    assert recorded["model"] == "sonnet"
    assert recorded["permission_mode"] == "bypassPermissions"
    assert recorded["disallowed_tools"] == ""
    assert "factory_submit" in recorded["mcp_payload"]["mcpServers"]
    assert "org_docs" in recorded["mcp_payload"]["mcpServers"]

    # Staged MCP JSON and stdlib submit script must be cleaned up in finally.
    after_tmp = set(glob.glob("/tmp/.factory_*"))
    assert after_tmp - before_tmp == set()
    assert not os.path.exists(recorded["mcp_config_path"])

    event_types = [e.get("type") for e in streamed_events]
    assert "message_update" in event_types
    assert "tool_execution_start" in event_types
    assert "tool_execution_end" in event_types


def test_explicit_api_key_opt_in_preserves_the_ambient_api_key():
    kept = sanitize_cli_env({
        "FACTORY_ENGINE": "cli",
        "CLAUDE_CODE_USE_API_KEY": "1",
        "ANTHROPIC_API_KEY": "sk-ant-explicit",
    })
    assert kept["ANTHROPIC_API_KEY"] == "sk-ant-explicit"


def test_observer_mode_enforces_readonly_disallowed_tools(tmp_path: Path, fake_engine_bin: Path):
    record_file = tmp_path / "observer_record.json"
    res = run_cli_direct(
        system_prompt="Observe only.",
        task_prompt="Inspect health.",
        workspace=str(tmp_path),
        env={
            "PATH": os.environ.get("PATH", ""),
            "FACTORY_ISOLATION": "none",
            "FACTORY_ENGINE_BIN": str(fake_engine_bin),
            "FACTORY_ENGINE": "cli",
            "FACTORY_WORKSPACE_READONLY": "1",
            "FAKE_CLAUDE_RECORD_FILE": str(record_file),
        },
    )
    assert res.succeeded is True
    recorded = json.loads(record_file.read_text(encoding="utf-8"))
    assert {"Write", "Edit", "MultiEdit", "Bash", "NotebookEdit"} <= set(recorded["disallowed_tools"].split(","))


@pytest.mark.parametrize(
    ("fake_mode", "expected_prefix"),
    [
        ("auth_error", "auth_error:"),
        ("rate_limit", "rate_limit:"),
    ],
)
def test_cli_engine_classifies_auth_and_rate_limit_failures(
    tmp_path: Path, fake_engine_bin: Path, fake_mode: str, expected_prefix: str,
):
    res = run_cli_direct(
        system_prompt="System",
        task_prompt="Task",
        workspace=str(tmp_path),
        env={
            "PATH": os.environ.get("PATH", ""),
            "FACTORY_ISOLATION": "none",
            "FACTORY_ENGINE_BIN": str(fake_engine_bin),
            "FACTORY_ENGINE": "cli",
            "FAKE_CLAUDE_MODE": fake_mode,
        },
    )
    assert res.succeeded is False
    assert res.status == "error"
    assert any(err.startswith(expected_prefix) for err in res.provider_errors)


@pytest.mark.asyncio
async def test_generic_agent_runner_dispatches_to_the_cli_engine_without_api_keys(
    tmp_path: Path, fake_engine_bin: Path, monkeypatch,
):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda _role: Ok({}))
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    # A local run's toolchain names directories on this host, as the local driver declares them.
    local_toolchain = EngineToolchain(version="test", home=str(tmp_path / "home"), artifact_root=str(tmp_path / "artifacts"))
    state = {"engine_toolchains": {"cli": local_toolchain}, "workspace": str(tmp_path), "task": "Run generic CLI node"}
    pinned_provider = {
        "id": "cli-engine", "display_name": "CLI Engine", "agent_provider": "cli_family", "base_url": None,
        "env_vars": {"FACTORY_AUTH_MODE": "ambient_sso"},
        "engines": {"cli": {"env_vars": {}, "bin": str(fake_engine_bin), "provider_family": "cli_family"}},
        "available_models": [],
    }
    config = {
        "node_name": "coder_generic",
        "node_type": "agent",
        "model": "sonnet",
        "resolved_provider": pinned_provider,
        "resolved_engine": {"name": "cli"},
        "task_prompt_template": "Solve: {{ task }}",
        "output_contract": {
            "submit_tool": "submit_coder_report",
            "output_file": ".pi-output/generic.json",
            "schema": {"type": "object", "required": ["status"], "properties": {"status": {"type": "string"}}},
        },
    }
    patch = await run_generic_agent(state, config)
    assert "error" not in patch
    assert patch["resolved_model_binding"]["resolved_provider"] == "cli_family"
    assert patch["step_evidence"]["total_tokens"] == 190
    assert patch["step_evidence"]["total_turns"] == 2


def test_provider_mapping_and_guards_accept_the_cli_engine_without_api_keys():
    mapped = _env_from_provider_dict({"agent_provider": "cli_family"}, "opus")
    assert mapped == {"PI_MODEL": "opus", "PI_PROVIDER": "cli_family"}
    assert should_use_cli_engine({**mapped, "FACTORY_ENGINE": "cli"})

    require_model_config({"FACTORY_ENGINE": "cli"}, "coder")
    require_model_config({"FACTORY_AUTH_MODE": "ambient_sso"}, "coder")
    require_model_config({"FACTORY_AGENT_BACKEND": "cli"}, "coder")
    reject_missing_provider_env({"FACTORY_ENGINE": "cli"})
    reject_missing_provider_env({"FACTORY_AUTH_MODE": "ambient_sso"})


def test_cli_backend_run_returns_agent_result_with_tokens_and_turns(
    tmp_path: Path, fake_engine_bin: Path,
):
    backend = CliBackend()
    result = backend.run(
        "coder.yaml",
        {"workspace": str(tmp_path), "task": "Implement feature", "agents_md": ""},
        container_id=None,
        workspace=str(tmp_path),
        env={
            "PATH": os.environ.get("PATH", ""),
            "FACTORY_ISOLATION": "none",
            "FACTORY_ENGINE_BIN": str(fake_engine_bin),
            "FACTORY_ENGINE": "cli",
            "PI_MODEL": "sonnet",
        },
    )
    assert result.succeeded is True
    assert result.tokens == 190
    assert result.turns == 2
    assert result.status == "completed"
    assert "Inspecting repository" in result.text
    assert '"type": "result"' in result.raw_output


def test_sandbox_mcp_staging_writes_and_cleans_up_in_finally(tmp_path: Path, fake_engine_bin: Path, monkeypatch):
    staged_writes: dict[str, str] = {}
    cleaned_paths: list[str] = []

    monkeypatch.setattr(
        "factory.agent_workspace.write_sandbox_file",
        lambda cid, path, content: staged_writes.update({path: content}),
    )
    monkeypatch.setattr(
        "factory.agent_workspace.exec_in_sandbox",
        lambda cid, cmd, cwd="/": cleaned_paths.extend(cmd[2:]) if cmd[:2] == ["rm", "-f"] else None,
    )
    monkeypatch.setattr(
        "factory.agent_workspace.interactive_argv",
        lambda cid, cmd, env, cwd, isolation=None: [str(fake_engine_bin), *cmd[1:]],
    )

    res = run_cli_direct(
        system_prompt="Sys",
        task_prompt="Task",
        workspace=str(tmp_path),
        container_id="cs-sandbox-1",
        output_file="/workspace/repo/.pi-output/coder.json",
        terminal_tool_name="submit_coder_report",
        submit_schema=CoderOutput.model_json_schema(),
        env={"FACTORY_ENGINE": "cli", "FACTORY_AUTH_MODE": "ambient_sso", "ANTHROPIC_API_KEY": "stale",
             "FACTORY_ENGINE_BIN": str(fake_engine_bin)},
    )
    assert res.succeeded is True
    scripts = [p for p in staged_writes if "role_submit_mcp_" in p]
    assert len(scripts) == 1
    mcp_files = [p for p in staged_writes if p.startswith("/tmp/.factory_cli_mcp_")]
    assert len(mcp_files) == 1
    assert set(cleaned_paths) == {scripts[0], mcp_files[0]}


def test_local_cli_bridge_fallback_streams_with_bridge_token(tmp_path: Path, monkeypatch):
    captured: dict = {}

    class _FakeStreamResp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Bridge reply"}]}})
            yield json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "Bridge reply", "num_turns": 1, "usage": {"input_tokens": 10, "output_tokens": 5}})

    def _fake_stream(method, url, *, json=None, headers=None, timeout=None):
        captured.update({"method": method, "url": url, "json": json, "headers": headers})
        return _FakeStreamResp()

    monkeypatch.setattr("factory.agents.backends._cli_bridge.httpx.stream", _fake_stream)

    res = run_cli_direct(
        system_prompt="Sys",
        task_prompt="Ping bridge",
        workspace=str(tmp_path),
        env={
            "FACTORY_ENGINE_BIN": "/nonexistent/cli-binary",
            "FACTORY_ENGINE": "cli",
            "PI_MODEL": "sonnet",
            "HOST_CLI_BRIDGE_URL": "http://host.docker.internal:8099",
            "HOST_CLI_BRIDGE_TOKEN": "tok-123",
        },
    )
    assert res.succeeded is True
    assert res.text == "Bridge reply"
    assert res.tokens == 15
    assert captured["url"] == "http://host.docker.internal:8099/run"
    assert captured["headers"] == {"X-Bridge-Token": "tok-123"}




def _direct_env(tmp_path: Path, fake_engine_bin: Path, **extra: str) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", ""), "FACTORY_ISOLATION": "none", "FACTORY_ENGINE_BIN": str(fake_engine_bin),
        "FACTORY_ENGINE": "cli", "FAKE_CLAUDE_RECORD_FILE": str(tmp_path / "rec.json"), **extra,
    }


def _recorded(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "rec.json").read_text(encoding="utf-8"))


def test_dispatch_direct_agent_passes_the_tool_list_to_the_cli(tmp_path: Path, fake_engine_bin: Path):
    from factory.agent_backend import dispatch_direct_agent
    dispatch_direct_agent(system_prompt="s", task_prompt="t", workspace=str(tmp_path),
                          env=_direct_env(tmp_path, fake_engine_bin), tools=["read", "grep"])
    allowed = _recorded(tmp_path)["allowed_tools"].split(",")
    assert {"Read", "Grep"} <= set(allowed)
    assert "Bash" not in allowed


def test_dispatch_direct_agent_passes_artifact_plugin_dirs_to_the_cli(tmp_path: Path, fake_engine_bin: Path):
    """Skills and plugins reach the CLI engine only as --plugin-dir flags; dropping
    them in dispatch would run the agent without them and report nothing."""
    from factory.agent_backend import dispatch_direct_agent
    plugin_dir = tmp_path / "skills-plugin"
    plugin_dir.mkdir()
    dispatch_direct_agent(system_prompt="s", task_prompt="t", workspace=str(tmp_path),
                          env=_direct_env(tmp_path, fake_engine_bin),
                          extra_pi_flags=["--plugin-dir", str(plugin_dir)])
    assert _recorded(tmp_path)["plugin_dirs"] == [str(plugin_dir)]


def test_role_readonly_also_disallows_shell_and_notebook(tmp_path: Path, fake_engine_bin: Path):
    run_cli_direct(system_prompt="s", task_prompt="t", workspace=str(tmp_path),
                           env=_direct_env(tmp_path, fake_engine_bin), role_readonly=True)
    disallowed = _recorded(tmp_path)["disallowed_tools"].split(",")
    assert {"Bash", "NotebookEdit", "Write", "Edit", "MultiEdit"} <= set(disallowed)


@pytest.mark.parametrize("raw", ["{not json", '["a"]'])
def test_malformed_org_mcp_config_raises(raw: str):
    from factory.agents.backends._cli_env import parse_org_mcp_servers
    with pytest.raises(ValueError):
        parse_org_mcp_servers({"FACTORY_MCP_SERVERS_JSON": raw})


def test_malformed_org_mcp_config_is_an_agent_failure(tmp_path: Path, fake_engine_bin: Path):
    from factory.role_runner import AgentExecutionError
    env = _direct_env(tmp_path, fake_engine_bin, FACTORY_MCP_SERVERS_JSON="{oops")
    with pytest.raises(AgentExecutionError):
        run_cli_direct(system_prompt="s", task_prompt="t", workspace=str(tmp_path), env=env)


def test_missing_engine_bin_fails_loudly_instead_of_naming_a_default(tmp_path: Path):
    from factory.role_runner import AgentExecutionError
    with pytest.raises(AgentExecutionError, match="FACTORY_ENGINE_BIN"):
        run_cli_direct(system_prompt="s", task_prompt="t", workspace=str(tmp_path), env={"FACTORY_ENGINE": "cli"})


def test_submit_tool_with_no_declared_fields_is_refused_before_staging(tmp_path: Path, fake_engine_bin: Path):
    """The 50-turn loop: a schema-less submit tool advertised `properties: {}` to the CLI engine."""
    from factory.role_runner import AgentExecutionError
    env = _direct_env(tmp_path, fake_engine_bin)
    with pytest.raises(AgentExecutionError, match="no declared fields"):
        run_cli_direct(system_prompt="s", task_prompt="t", workspace=str(tmp_path), env=env,
                               terminal_tool_name="submit_x", output_file=str(tmp_path / "o.json"), submit_schema=None)
