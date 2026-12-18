"""WP2-I: a read-only or tool-restricted agent is restricted on both engines and in every sandbox mode."""

import json
import stat
from pathlib import Path

import pytest

from factory.agents.backends.pi import PIResult
from factory.tests._engine_toolchains import RUN_TOOLCHAINS
from factory.generic_agent_runner import run_generic_agent
from factory.generic_agent_setup import generic_role_cfg
from factory.locked_paths import ReadonlyConfigError
from factory.result import Ok
from factory.tests._git_workspace import make_git_workspace
from factory.engines.pi_launch import ENGINE_TOOLS_EXTENSION, _REPO_ROOT
from factory.tests._pinned_provider_stubs import CLI_PROVIDER, LOCAL_PROVIDER, stamp_of

_FAKE_CLI = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_CLI_ARGV_FILE"], "w") as fh:
    json.dump(sys.argv[1:], fh)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "{}",
                  "num_turns": 1, "usage": {"input_tokens": 1, "output_tokens": 1}}), flush=True)
"""


@pytest.fixture(autouse=True)
def _no_agent_profile(monkeypatch):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))


def _config(provider=LOCAL_PROVIDER, **extra) -> dict:
    return {"node_name": "reviewer", "task_prompt_template": "look", "model": "m",
            "provider_id": provider["id"], "resolved_provider": provider,
            "resolved_engine": stamp_of(provider), **extra}


def _capture_pi(monkeypatch) -> dict:
    captured: dict = {}

    def fake_run_pi_direct(**kwargs):
        captured.update(kwargs)
        return PIResult(text="{}", tokens=1, status="completed", returncode=0, raw_stderr="")

    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", fake_run_pi_direct)
    return captured


def _cli_provider(tmp_path: Path, monkeypatch) -> tuple[dict, Path]:
    script = tmp_path / "fake-cli"
    script.write_text(_FAKE_CLI)
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    argv_file = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_CLI_ARGV_FILE", str(argv_file))
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    provider = {**CLI_PROVIDER, "env_vars": {"FAKE_CLI_ARGV_FILE": str(argv_file)},
                "engines": {"cli": {"env_vars": {}, "bin": str(script)}}}
    return provider, argv_file


def _flag_value(argv: list[str], flag: str) -> list[str]:
    return argv[argv.index(flag) + 1].split(",") if flag in argv else []


def test_a_bare_true_readonly_means_the_whole_workspace():
    assert generic_role_cfg({"execution_environment": {"readonly": True}})["readonly"] == ["."]


def test_a_readonly_setting_that_is_not_a_folder_list_is_refused_by_name():
    with pytest.raises(ReadonlyConfigError):
        generic_role_cfg({"execution_environment": {"readonly": "tests/"}})


@pytest.mark.asyncio
async def test_node_config_with_readonly_true_runs_read_only_on_pi(monkeypatch, tmp_path):
    tmp_path = make_git_workspace(tmp_path, monkeypatch)
    captured = _capture_pi(monkeypatch)
    config = _config(execution_environment={"readonly": True})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    assert "error" not in result
    assert captured["extra_pi_flags"] == ["--no-extensions", "--tools", "read,grep,find,ls"]


@pytest.mark.asyncio
async def test_pi_node_with_a_tool_list_gets_exactly_those_tools(monkeypatch, tmp_path):
    captured = _capture_pi(monkeypatch)
    config = _config(skills={"tools": ["read", "grep", "find", "ls"]})

    await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    assert captured["extra_pi_flags"] == ["--no-extensions", "--tools", "read,grep,find,ls"]


@pytest.mark.asyncio
async def test_legacy_pi_tools_are_the_tool_list_when_tools_is_absent(monkeypatch, tmp_path):
    captured = _capture_pi(monkeypatch)
    config = _config(skills={"pi_tools": ["read", "bash"]})

    await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    flags = captured["extra_pi_flags"]
    assert flags[-2:] == ["--tools", "read,bash"]
    assert flags[:3] == ["--no-extensions", "-e", str(_REPO_ROOT / ENGINE_TOOLS_EXTENSION)]  # bash arrives bounded, via the shared extension


@pytest.mark.asyncio
async def test_whole_workspace_readonly_on_the_cli_engine_disallows_shell_and_write_tools(monkeypatch, tmp_path):
    provider, argv_file = _cli_provider(tmp_path, monkeypatch)
    tmp_path = make_git_workspace(tmp_path, monkeypatch)
    config = _config(provider, execution_environment={"readonly": ["."]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    assert "error" not in result, result
    disallowed = _flag_value(json.loads(argv_file.read_text()), "--disallowedTools")
    assert {"Bash", "Write", "Edit"} <= set(disallowed)


@pytest.mark.asyncio
async def test_reviewer_tool_list_restricts_the_cli_engine(monkeypatch, tmp_path):
    provider, argv_file = _cli_provider(tmp_path, monkeypatch)
    config = _config(provider, skills={"tools": ["read", "grep", "find", "ls"]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    assert "error" not in result, result
    allowed = _flag_value(json.loads(argv_file.read_text()), "--allowedTools")
    assert {"Read", "Grep", "Glob"} <= set(allowed) and "LS" not in allowed and "Bash" not in allowed


@pytest.mark.asyncio
async def test_a_tool_name_with_no_mapping_fails_the_node_with_a_routable_error_on_pi(monkeypatch, tmp_path):
    captured = _capture_pi(monkeypatch)
    config = _config(skills={"tools": ["read", "teleport"]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    assert "teleport" in result["error"]
    assert captured == {}


@pytest.mark.asyncio
async def test_a_tool_name_with_no_mapping_fails_the_node_with_a_routable_error_on_cli(monkeypatch, tmp_path):
    provider, argv_file = _cli_provider(tmp_path, monkeypatch)
    config = _config(provider, skills={"tools": ["teleport"]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    assert "teleport" in result["error"]
    assert not argv_file.exists()


@pytest.mark.asyncio
async def test_a_change_in_a_readonly_folder_is_undone_without_a_container(monkeypatch, tmp_path):
    workspace = make_git_workspace(tmp_path, monkeypatch, {"tests/t.py": "original\n"})

    def vandal(**kwargs):
        (workspace / "tests" / "t.py").write_text("vandalized\n")
        return PIResult(text="{}", tokens=1, status="completed", returncode=0, raw_stderr="")

    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", vandal)
    config = _config(execution_environment={"readonly": ["tests/"]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(workspace)}, config, run_id="r1")

    assert "error" not in result, result
    assert (workspace / "tests" / "t.py").read_text() == "original\n"
