"""Unit tests for factory.runtime_artifacts and Pin runtime wiring."""

from __future__ import annotations

from factory.engines.types import EngineSupport
from factory.tests._engine_toolchains import RUN_TOOLCHAINS
from factory.result import Ok
import json
import os
import subprocess
from dataclasses import dataclass

import pytest
from factory.tests._git_workspace import make_git_workspace
from factory.tests._pinned_provider_stubs import LOCAL_PROVIDER, stamp_of

from factory import pipeline_setup, runtime_artifacts
from factory.agents.backends.pi import PIResult
from factory.catalog_nodes._github_client import RegistryCredential
from factory.cycle_input import LoopCycleInput
from factory.composition.node_config import node_config_from_closure
from factory.generic_agent_runner import run_generic_agent


def test_inject_resolved_artifacts_into_prompt_is_clean_and_idempotent():
    assert runtime_artifacts.inject_resolved_artifacts_into_prompt(None, None) is None
    assert runtime_artifacts.inject_resolved_artifacts_into_prompt("Base", {}) == "Base"

    resolved = {
        "skills_docs": [{"name": "prod-triage", "description": "Triage prod", "tools": ["grep"], "instructions": "Check logs."}],
        "prompts": [{"name": "incident", "description": "Triage template", "template": "Summarize errors."}],
        "plugins": [{"name": "aws-ops", "version": "1.2.0", "kind": "git_bundle", "description": "AWS helpers"}],
    }
    first = runtime_artifacts.inject_resolved_artifacts_into_prompt("Base system prompt.", resolved)
    assert first is not None
    assert "### Skill: prod-triage" in first
    assert "Allowed tools: grep" in first
    assert "Check logs." in first
    assert "### Prompt: incident" in first
    assert "- aws-ops (v1.2.0, git_bundle): AWS helpers" in first

    second = runtime_artifacts.inject_resolved_artifacts_into_prompt(first, resolved)
    assert second == first


def test_extract_mcp_server_configs_normalizes_direct_and_plugin_servers():
    resolved = {
        "mcp_servers": [
            {"name": "fs", "transport": "stdio", "command": "npx", "args": ["-y", "fs"], "env_vars": {"ROOT": "/ws"}},
            {"name": "docs", "transport": "streamable_http", "url": "https://docs.example.com/mcp", "headers": {"X-Key": "1"}},
        ],
        "plugins": [{"name": "p1", "manifest": {"mcpServers": {
            "fs": {"command": "should-not-override"},
            "cw": {"command": "uvx", "args": ["cw-mcp"], "env": {"AWS_REGION": "us-east-1"}},
        }}}],
    }

    configs = runtime_artifacts.extract_mcp_server_configs(resolved)

    assert list(configs.keys()) == ["cw", "docs", "fs"]
    assert configs["fs"] == {"transport": "stdio", "command": "npx", "args": ["-y", "fs"], "env": {"ROOT": "/ws"}}
    assert configs["docs"] == {"transport": "streamable_http", "url": "https://docs.example.com/mcp", "headers": {"X-Key": "1"}}
    assert configs["cw"] == {"transport": "stdio", "command": "uvx", "args": ["cw-mcp"], "env": {"AWS_REGION": "us-east-1"}}


def test_is_observer_mode_checks_execution_mode_and_closure():
    assert runtime_artifacts.is_observer_mode("observer", None) is True
    assert runtime_artifacts.is_observer_mode(None, {"execution_mode": "observer"}) is True
    assert runtime_artifacts.is_observer_mode("standard", {"execution_mode": "observer"}) is False
    assert runtime_artifacts.is_observer_mode(None, {}) is False


@pytest.mark.asyncio
async def test_maybe_login_ghcr_skips_non_ghcr_images(monkeypatch):
    async def fail_fetch(**_kwargs):
        raise AssertionError("fetch_registry_token must not be called for non-GHCR images")

    monkeypatch.setattr(runtime_artifacts, "fetch_registry_token", fail_fetch)
    assert await runtime_artifacts.maybe_login_ghcr("software-factory-sandbox-python:latest", "http://orch") is False


@pytest.mark.asyncio
async def test_maybe_login_ghcr_logs_in_via_stdin_and_redacts_secret_on_failure(monkeypatch):
    calls: list[dict] = []

    async def fake_fetch(ctx=None):
        calls.append({"ctx": ctx})
        return RegistryCredential(username="x-access-token", token="ghs_super_secret_tok")

    def fake_run_ok(cmd, **kwargs):
        calls.append({"cmd": cmd, "input": kwargs.get("input")})
        return subprocess.CompletedProcess(cmd, 0, stdout="Login Succeeded", stderr="")

    monkeypatch.setattr(runtime_artifacts, "fetch_registry_token", fake_fetch)
    monkeypatch.setattr(subprocess, "run", fake_run_ok)

    logged_in = await runtime_artifacts.maybe_login_ghcr("ghcr.io/org/sandbox:v1", "http://orch:5085")
    assert logged_in is True
    assert calls[0]["ctx"] == {"orchestrator_url": "http://orch:5085"}
    assert calls[1]["cmd"] == ["docker", "login", "ghcr.io", "-u", "x-access-token", "--password-stdin"]
    assert calls[1]["input"] == "ghs_super_secret_tok"

    def fake_run_fail(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="denied for token ghs_super_secret_tok")

    monkeypatch.setattr(subprocess, "run", fake_run_fail)
    with pytest.raises(RuntimeError) as exc_info:
        await runtime_artifacts.maybe_login_ghcr("ghcr.io/org/sandbox:v1", "http://orch:5085")
    assert "ghs_super_secret_tok" not in str(exc_info.value)
    assert "***" in str(exc_info.value)


def test_node_config_from_closure_injects_resolved_artifacts_and_mcps():
    node = {
        "id": "obs", "kind": "agent", "name": "obs", "version": 1,
        "config": {
            "prompt": {"system": "Observe prod.", "task_template": "Check {task}"},
            "model_binding": {"model": "small-model", "provider_id": "local"},
            "resolved_artifacts": {
                "skills_docs": [{"name": "triage", "description": "D", "instructions": "Read metrics.", "tools": []}],
                "mcp_servers": [{"name": "cw", "transport": "stdio", "command": "cw-mcp", "args": [], "env_vars": {}}],
                "plugins": [],
            },
        },
    }

    cfg = node_config_from_closure(node)
    assert "### Skill: triage" in cfg["system_prompt"]
    assert cfg["mcp_servers"] == {"cw": {"transport": "stdio", "command": "cw-mcp", "args": [], "env": {}}}


@pytest.mark.asyncio
async def test_run_generic_agent_injects_artifacts_mcp_env_and_observer_readonly(monkeypatch, tmp_path):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))
    captured: dict = {}

    def fake_enforce_readonly(role_cfg, container_id, role_name):
        captured["readonly"] = role_cfg.get("readonly")

    def fake_run_pi_direct(**kwargs):
        captured.update(kwargs)
        return PIResult(text="{}", tokens=12, status="completed", returncode=0, raw_stderr="")

    monkeypatch.setattr("factory.role_runner._enforce_readonly", fake_enforce_readonly)
    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", fake_run_pi_direct)

    workspace = make_git_workspace(tmp_path, monkeypatch)
    state = {**RUN_TOOLCHAINS, "workspace": str(workspace), "closure": {"execution_mode": "observer"}}
    config = {
        "node_name": "obs", "task_prompt_template": "Inspect", "model": "M1", "provider_id": "P1",
        "resolved_provider": LOCAL_PROVIDER, "resolved_engine": stamp_of(LOCAL_PROVIDER),
        "system_prompt": "Base.",
        "resolved_artifacts": {
            "skills_docs": [{"name": "triage", "instructions": "Inspect only."}],
            "mcp_servers": [{"name": "cw", "transport": "stdio", "command": "cw-mcp"}],
            "plugins": [],
        },
    }

    result = await run_generic_agent(state, config, run_id="r-obs")
    assert "error" not in result
    assert "### Skill: triage" in captured["system_prompt"]
    assert json.loads(captured["env"]["FACTORY_MCP_SERVERS_JSON"])["cw"]["command"] == "cw-mcp"
    assert captured["env"]["FACTORY_EXECUTION_MODE"] == "observer"
    assert captured["env"]["FACTORY_WORKSPACE_READONLY"] == "1"
    assert "." in captured["readonly"]


@dataclass
class _CycleInputWithMode(LoopCycleInput):
    SandboxMode: str | None = None
    ExecutionMode: str | None = None


@pytest.mark.asyncio
async def test_initialize_cycle_state_observer_skips_clone_and_honors_sandbox_mode_and_ghcr(monkeypatch):
    monkeypatch.setenv("FACTORY_CONTEXT_SERVICE_URL", "http://ctx")
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "local")
    monkeypatch.setattr("factory.observability.get_client", lambda: None)

    class _FakeReg:
        def register(self, _rid):
            pass

        def unregister(self, _rid):
            pass

    monkeypatch.setattr(pipeline_setup, "_run_registry", lambda: _FakeReg())

    # Case 1: observer mode with RepoUrl="observer/none" skips create_sandbox & prepare_branch
    monkeypatch.setattr(pipeline_setup, "create_sandbox", lambda **_kw: (_ for _ in ()).throw(AssertionError("no clone")))
    monkeypatch.setattr(pipeline_setup, "prepare_branch", lambda *_a: (_ for _ in ()).throw(AssertionError("no branch")))
    obs_inp = _CycleInputWithMode(
        RunId="r-obs-none", TaskId="t-obs", PinId="p1", ContentHash="h1", CycleNumber=0,
        Closure={"entry_node": "obs", "execution_mode": "observer", "nodes": [], "edges": []},
        RepoUrl="observer/none", ProviderEnvVars={"OPENAI_API_KEY": "local"},
    )
    obs_state = await pipeline_setup.initialize_cycle_state(obs_inp)
    assert obs_state.provider_env["FACTORY_EXECUTION_MODE"] == "observer"
    assert obs_state.provider_env["FACTORY_WORKSPACE_READONLY"] == "1"

    # Case 2: SandboxMode="docker" + ghcr.io image triggers maybe_login_ghcr before create_sandbox and skips prepare_branch in observer
    events: list[str] = []

    async def fake_ghcr(image, orch_url=None):
        events.append(f"ghcr:{image}")
        return True

    def fake_create(**kw):
        events.append(f"create:{os.environ.get('FACTORY_SANDBOX_MODE')}:{kw['image']}")
        return ("cid-1", "/tmp/ws")

    monkeypatch.setattr(pipeline_setup, "_sandbox_image", lambda _stack: "ghcr.io/acme/sandbox:v2")
    monkeypatch.setattr(pipeline_setup, "maybe_login_ghcr", fake_ghcr)
    monkeypatch.setattr(pipeline_setup, "create_sandbox", fake_create)
    monkeypatch.setattr(pipeline_setup, "engine_support", lambda *_a, **_k: Ok(EngineSupport("image", {})))
    monkeypatch.setattr(pipeline_setup, "collect_sandbox_env", lambda *_a: {"GITHUB_TOKEN": "gh"})
    monkeypatch.setattr(pipeline_setup, "destroy_sandbox", lambda *_a: events.append("destroy"))

    ghcr_inp = _CycleInputWithMode(
        RunId="r-ghcr", TaskId="t-ghcr", PinId="p1", ContentHash="h1", CycleNumber=0,
        Closure={"entry_node": "obs", "execution_mode": "observer", "nodes": [], "edges": []},
        RepoUrl="https://github.com/acme/app.git", Stack="python", SandboxMode="docker",
        ProviderEnvVars={"OPENAI_API_KEY": "local"},
    )
    await pipeline_setup.initialize_cycle_state(ghcr_inp)
    assert events == ["ghcr:ghcr.io/acme/sandbox:v2", "create:docker:ghcr.io/acme/sandbox:v2"]
    assert os.environ.get("FACTORY_SANDBOX_MODE") == "docker"

    await pipeline_setup.cleanup_cycle_sandbox("cid-1", "/tmp/ws", run_id="r-ghcr")
    assert events[-1] == "destroy"
    assert os.environ.get("FACTORY_SANDBOX_MODE") == "local"


def test_merge_bound_params_and_claim_to_cycle_input():
    from factory.cycle_checkpoint import claim_to_cycle_input

    base = {"node_name": "probe", "params": {"timeout_seconds": 5}}
    assert runtime_artifacts.merge_bound_params(base, None) is base
    assert runtime_artifacts.merge_bound_params(base, {}) is base

    merged = runtime_artifacts.merge_bound_params(
        base, {"url": "http://orchestrator:8080/health", "timeout_seconds": 30},
    )
    assert merged["params"] == {"url": "http://orchestrator:8080/health", "timeout_seconds": 5}
    assert base["params"] == {"timeout_seconds": 5}

    agent_cfg = {"node_name": "coder", "node_type": "agent", "params": [{"key": "workspace"}]}
    assert runtime_artifacts.merge_bound_params(agent_cfg, {"stack": "dotnet"}) is agent_cfg

    inp = claim_to_cycle_input({
        "run_id": "run-1", "pin_id": "pin-1", "cycle_number": 0,
        "pin": {
            "closure": {"entry_node": "probe", "nodes": [], "edges": []},
            "bound_params": {"url": "http://svc/health", "sandbox_mode": "local"},
            "loop": {"name": "prod_observer"},
        },
    })
    assert inp.BoundParams == {"url": "http://svc/health", "sandbox_mode": "local"}
    assert inp.SandboxMode == "local"


def test_materialized_skills_and_plugins_are_no_longer_rendered_into_the_prompt():
    resolved = {
        "skills_docs": [{"name": "triage", "instructions": "SECRET-INSTRUCTIONS", "files": [{"path": "SKILL.md", "content": "x"}]}],
        "plugins": [{"name": "aws-ops", "version": "1.0.0", "files": [{"path": "skills/a/SKILL.md", "content": "x"}]}],
        "prompts": [{"name": "incident", "template": "Summarize errors."}],
    }

    rendered = runtime_artifacts.inject_resolved_artifacts_into_prompt("Base", resolved)

    assert "SECRET-INSTRUCTIONS" not in rendered and "aws-ops" not in rendered
    assert "Summarize errors." in rendered


def test_a_skill_row_from_before_files_existed_still_reaches_the_agent_as_text():
    resolved = {"skills_docs": [{"name": "old", "instructions": "Check logs.", "files": []}]}

    assert "Check logs." in runtime_artifacts.inject_resolved_artifacts_into_prompt("Base", resolved)


@pytest.mark.parametrize("entry", [
    {"mcp_servers": [{"name": "broken", "transport": "stdio"}]},
    {"plugins": [{"name": "p", "manifest": {"mcpServers": {"broken": {"env": {"A": "1"}}}}}]},
])
def test_an_mcp_server_with_neither_command_nor_url_raises_naming_it(entry):
    with pytest.raises(ValueError, match="broken"):
        runtime_artifacts.extract_mcp_server_configs(entry)
