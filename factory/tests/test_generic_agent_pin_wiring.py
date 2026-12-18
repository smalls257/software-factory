import json
"""Pin wiring contract: output_contract, skills, and execution_environment reach role_runner."""

from factory.result import Ok
from factory.tests._engine_toolchains import RUN_TOOLCHAINS
import pytest

from factory.agents.backends.pi import BudgetOutcome, PIResult, TurnBudgetExceeded
from factory.generic_agent_runner import run_generic_agent
from factory.tests._git_workspace import make_git_workspace
from factory.tests._pinned_provider_stubs import LOCAL_PROVIDER, stamp_of
from factory.tests._submitting_pi import host_runs_unisolated, submitting_pi

_CODER_OUTPUT_CONTRACT = {
    "submit_tool": "submit_coder_report",
    "output_file": ".pi-output/coder.json",
}


def _no_agent_profile(monkeypatch):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))


@pytest.mark.asyncio
async def test_output_contract_declared_by_pin_rejects_empty_json_reply(monkeypatch, tmp_path):
    _no_agent_profile(monkeypatch)
    host_runs_unisolated(monkeypatch)
    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", submitting_pi("{}"))
    state = {**RUN_TOOLCHAINS, "workspace": str(tmp_path)}
    config = {
        "node_name": "reviewer",
        "task_prompt_template": "review this",
        "model": "M-registry",
        "provider_id": "P-registry",
        "resolved_provider": LOCAL_PROVIDER, "resolved_engine": stamp_of(LOCAL_PROVIDER),
        "output_contract": _CODER_OUTPUT_CONTRACT,
    }

    result = await run_generic_agent(state, config, run_id="r1")

    assert "error" in result
    assert "empty JSON object" in result["error"]
    assert "agent_output" not in result


@pytest.mark.asyncio
async def test_output_contract_declared_by_pin_accepts_nonempty_json_reply(monkeypatch, tmp_path):
    _no_agent_profile(monkeypatch)
    host_runs_unisolated(monkeypatch)
    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct",
                        submitting_pi('{"summary": "reviewed the diff, no blocking issues"}'))
    state = {**RUN_TOOLCHAINS, "workspace": str(tmp_path)}
    config = {
        "node_name": "reviewer",
        "task_prompt_template": "review this",
        "model": "M-registry",
        "provider_id": "P-registry",
        "resolved_provider": LOCAL_PROVIDER, "resolved_engine": stamp_of(LOCAL_PROVIDER),
        "output_contract": _CODER_OUTPUT_CONTRACT,
    }

    result = await run_generic_agent(state, config, run_id="r1")

    assert "error" not in result
    assert result["agent_output"] == "Submitted."
    assert "reviewed the diff, no blocking issues" in json.dumps(result)


@pytest.mark.asyncio
async def test_skills_declared_by_pin_produces_pi_extension_flag_and_output_file_env(monkeypatch):
    _no_agent_profile(monkeypatch)
    captured = {}

    def fake_run_pi_direct(**kwargs):
        captured.update(kwargs)
        return PIResult(text="", tokens=5, status="completed", returncode=0, raw_stderr="")

    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", fake_run_pi_direct)

    state = {**RUN_TOOLCHAINS, "workspace": "/tmp/ws"}
    config = {
        "node_name": "coder",
        "task_prompt_template": "implement this",
        "model": "M-registry",
        "provider_id": "P-registry",
        "resolved_provider": LOCAL_PROVIDER, "resolved_engine": stamp_of(LOCAL_PROVIDER),
        "output_contract": _CODER_OUTPUT_CONTRACT,
        "skills": {
            "pi_extension": "extensions/mine.ts",
            "pi_tools": ["read", "grep"],
        },
    }

    await run_generic_agent(state, config, run_id="r1")

    assert captured["extra_pi_flags"] is not None
    assert "-e" in captured["extra_pi_flags"]
    ext_index = captured["extra_pi_flags"].index("-e")
    assert captured["extra_pi_flags"][ext_index + 1].endswith("extensions/mine.ts")
    assert captured["env"].get("FACTORY_OUTPUT_FILE", "").endswith(".pi-output/coder.json")


@pytest.mark.asyncio
async def test_execution_environment_declared_by_pin_reaches_isolation_and_retry_budget(monkeypatch, tmp_path):
    _no_agent_profile(monkeypatch)
    captured = {}

    def fake_isolation_for_role(role_cfg, env=None):
        captured["isolation_role_cfg"] = role_cfg
        from factory.isolation.none import NoIsolation
        return NoIsolation()

    def fake_enforce_readonly(role_cfg, container_id, role_name):
        captured["readonly_role_cfg"] = role_cfg

    attempts = []

    def fake_run_pi_direct(**kwargs):
        attempts.append(kwargs)
        return PIResult(text="{}", tokens=5, status="completed", returncode=0, raw_stderr="")

    monkeypatch.setattr("factory.isolation.isolation_for_role", fake_isolation_for_role)
    monkeypatch.setattr("factory.role_runner._enforce_readonly", fake_enforce_readonly)
    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", fake_run_pi_direct)

    state = {**RUN_TOOLCHAINS, "workspace": str(make_git_workspace(tmp_path, monkeypatch))}
    config = {
        "node_name": "coder",
        "task_prompt_template": "implement this",
        "model": "M-registry",
        "provider_id": "P-registry",
        "resolved_provider": LOCAL_PROVIDER, "resolved_engine": stamp_of(LOCAL_PROVIDER),
        "output_contract": _CODER_OUTPUT_CONTRACT,
        "execution_environment": {
            "unix_user": "agent-coder",
            "readonly": ["/etc"],
            "max_retries": 2,
        },
    }

    result = await run_generic_agent(state, config, run_id="r1")

    assert "error" in result
    assert captured["isolation_role_cfg"] == {"unix_user": "agent-coder", "readonly": ["/etc"]}
    assert captured["readonly_role_cfg"] == {"unix_user": "agent-coder", "readonly": ["/etc"]}
    assert len(attempts) == 3


@pytest.mark.asyncio
async def test_an_agent_that_runs_out_of_time_reports_an_error_the_loop_can_route(monkeypatch):
    """Raising here ended the run before the loop could publish the work already done."""
    _no_agent_profile(monkeypatch)

    def out_of_time(**kwargs):
        raise TurnBudgetExceeded(
            log_label="test_writer", outcome=BudgetOutcome(kind="wall_clock_seconds", consumed=901, limit=900))

    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", out_of_time)
    config = {"node_name": "test_writer", "task_prompt_template": "t", "model": "m", "provider_id": "p", "resolved_provider": LOCAL_PROVIDER,
              "resolved_engine": stamp_of(LOCAL_PROVIDER)}

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": "/tmp/ws"}, config, run_id="r1")

    assert "budget exceeded" in result["error"]
