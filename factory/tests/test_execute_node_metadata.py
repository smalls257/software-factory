"""run_cycle_node must return the resolved model binding and step evidence."""

from factory.result import Ok
from factory.tests._engine_toolchains import RUN_TOOLCHAINS
from types import SimpleNamespace

import pytest

import factory.generic_agent_runner as gar
import factory.node_executor as ne
from factory.node_executor import NodeRunResult, run_cycle_node


def test_node_run_result_defaults_metadata_to_none():
    out = NodeRunResult(patch={})
    assert out.metadata is None


@pytest.mark.asyncio
async def test_function_ref_arm_lifts_the_binding_off_state(monkeypatch):
    recorded = {
        "resolved_model": "M-catalog",
        "resolved_provider": "P-catalog",
        "model_source": "catalog",
        "provider_source": "catalog",
    }

    def fake_node(state):
        state.resolved_model_binding = recorded
        return {"status": "ok"}

    monkeypatch.setattr(ne, "load_node_function", lambda ref: fake_node)

    result = await run_cycle_node(
        {"task": "t"},
        run_id="r1",
        node_config={"node_name": "coder", "function_ref": "x:y", "node_type": "agent"},
    )

    assert result.metadata == recorded


@pytest.mark.asyncio
async def test_generic_arm_lifts_the_binding_out_of_the_patch(monkeypatch):
    recorded = {
        "resolved_model": "M-config",
        "resolved_provider": "P-catalog",
        "model_source": "config_provider_env",
        "provider_source": "catalog",
    }

    async def fake_generic(state, config, *, run_id=None):
        return {"status": "ok", "resolved_model_binding": recorded}

    monkeypatch.setattr(ne, "run_generic_agent", fake_generic)

    result = await run_cycle_node(
        {"task": "t"},
        run_id="r1",
        node_config={"node_name": "planner", "node_type": "agent"},
    )

    assert result.metadata == recorded
    assert "resolved_model_binding" not in result.patch


@pytest.mark.asyncio
async def test_a_failed_generic_node_still_reports_the_model_it_ran_on(monkeypatch):
    recorded = {
        "resolved_model": "M-catalog",
        "resolved_provider": "P-catalog",
        "model_source": "catalog",
        "provider_source": "catalog",
    }

    async def fake_generic(state, config, *, run_id=None):
        return {"error": "RoleOutputInvalid: no JSON found", "resolved_model_binding": recorded}

    monkeypatch.setattr(ne, "run_generic_agent", fake_generic)

    result = await run_cycle_node(
        {"task": "t"},
        run_id="r1",
        node_config={"node_name": "planner", "node_type": "agent"},
    )

    assert result.metadata == recorded
    assert result.patch["error"].startswith("RoleOutputInvalid")


@pytest.mark.asyncio
async def test_generic_agent_reports_the_layer_that_actually_overrode_the_model(monkeypatch):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))
    monkeypatch.setattr(gar, "agent_env_overrides", lambda role: Ok({}), raising=False)

    captured_env = {}

    def fake_run_pi_direct(**kwargs):
        captured_env.update(kwargs["env"])
        return SimpleNamespace(text="{}", tokens=0, turns=0, status="completed", returncode=0, raw_stderr="", succeeded=True, tool_validation_errors=[], provider_errors=[])

    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", fake_run_pi_direct)

    state = {
        **RUN_TOOLCHAINS,
        "workspace": "",
        "provider_env": {"FACTORY_ISOLATION": "none"},
    }
    config = {
        "node_name": "planner",
        "model": "M-catalog",
        "provider_id": "compat_chat",
        "resolved_provider": _PINNED_PROVIDER, "resolved_engine": {"name": "pi"},
        "provider_env": {"PI_MODEL": "M-config-override"},
    }

    result = await gar.run_generic_agent(state, config, run_id="r1")

    binding = result["resolved_model_binding"]
    assert binding["resolved_model"] == "M-config-override"
    assert binding["model_source"] == "config_provider_env"
    assert captured_env["PI_MODEL"] == "M-config-override"


_PINNED_PROVIDER = {
    "id": "compat_chat", "display_name": "Compat Chat", "agent_provider": "compat_chat", "base_url": None,
    "env_vars": {}, "available_models": [],
    "engines": {"pi": {"env_vars": {}, "provider_family": "compat_chat"}},
}

BINDING = {
    "resolved_model": "M-catalog",
    "resolved_provider": "P-catalog",
    "model_source": "catalog",
    "provider_source": "catalog",
}


def _function_ref_node(monkeypatch, patch, binding=None):
    def fake_node(state):
        state.resolved_model_binding = binding
        return dict(patch)

    monkeypatch.setattr(ne, "load_node_function", lambda ref: fake_node)
    return {"node_name": "score_pull_request_risk", "function_ref": "x:y", "node_type": "agent"}


@pytest.mark.asyncio
async def test_node_step_evidence_rides_the_metadata_not_the_patch(monkeypatch):
    evidence = {"classification": "auto_merge", "risk_score": 0.1}
    patch = {"pr_classification": "auto_merge", "step_evidence": dict(evidence)}
    cfg = _function_ref_node(monkeypatch, patch, dict(BINDING))

    result = await run_cycle_node({"task": "t"}, run_id="r1", node_config=cfg)

    assert result.metadata == {**BINDING, **evidence}
    assert "step_evidence" not in result.patch
    assert result.patch["pr_classification"] == "auto_merge"


@pytest.mark.asyncio
async def test_evidence_alone_becomes_the_metadata(monkeypatch):
    cfg = _function_ref_node(monkeypatch, {"step_evidence": {"classification": "needs_human_review"}})

    result = await run_cycle_node({"task": "t"}, run_id="r1", node_config=cfg)

    assert result.metadata == {"classification": "needs_human_review"}


@pytest.mark.asyncio
async def test_generic_arm_also_lifts_step_evidence(monkeypatch):
    async def fake_generic(state, config, *, run_id=None):
        return {"status": "ok", "resolved_model_binding": dict(BINDING), "step_evidence": {"verdict": "pass"}}

    monkeypatch.setattr(ne, "run_generic_agent", fake_generic)

    result = await run_cycle_node(
        {"task": "t"}, run_id="r1", node_config={"node_name": "planner", "node_type": "agent"},
    )

    assert result.metadata == {**BINDING, "verdict": "pass"}
    assert "step_evidence" not in result.patch


@pytest.mark.asyncio
async def test_evidence_colliding_with_the_binding_raises(monkeypatch):
    cfg = _function_ref_node(monkeypatch, {"step_evidence": {"resolved_model": "liar"}}, dict(BINDING))

    with pytest.raises(ValueError, match="resolved_model"):
        await run_cycle_node({"task": "t"}, run_id="r1", node_config=cfg)


@pytest.mark.asyncio
async def test_node_without_evidence_keeps_metadata_none(monkeypatch):
    cfg = _function_ref_node(monkeypatch, {"status": "ok"})

    result = await run_cycle_node({"task": "t"}, run_id="r1", node_config=cfg)

    assert result.metadata is None


@pytest.mark.asyncio
async def test_function_ref_node_persists_role_tokens_turns_and_trace_id(monkeypatch):
    from pydantic import BaseModel
    from factory.role_runner import _run_role_engine

    class _Out(BaseModel):
        status: str

    def fake_node(state):
        state.resolved_model_binding = dict(BINDING)
        _run_role_engine(
            "coder",
            _Out,
            None,
            None,
            0,
            lambda _attempt, _err: SimpleNamespace(
                text='{"status": "done"}',
                tokens=840,
                turns=4,
                status="completed",
                returncode=0,
                raw_stderr="",
                succeeded=True,
                tool_validation_errors=[],
                provider_errors=[],
            ),
        )
        return {"last_commit_sha": "abc"}

    monkeypatch.setattr(ne, "load_node_function", lambda ref: fake_node)

    result = await run_cycle_node(
        {"task": "t", "trace_id": "lf-trace-777"},
        run_id="r1",
        node_config={"node_name": "coder", "function_ref": "x:y", "node_type": "agent"},
    )

    assert result.metadata == {
        **BINDING,
        "total_tokens": 840,
        "total_turns": 4,
        "trace_id": "lf-trace-777",
    }


@pytest.mark.asyncio
async def test_generic_agent_persists_tokens_turns_and_trace_id(monkeypatch):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))
    monkeypatch.setattr(gar, "agent_env_overrides", lambda role: Ok({}), raising=False)

    def fake_run_pi_direct(**_kwargs):
        return SimpleNamespace(
            text="{}",
            tokens=512,
            turns=2,
            status="completed",
            returncode=0,
            raw_stderr="",
            succeeded=True,
            tool_validation_errors=[],
            provider_errors=[],
        )

    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", fake_run_pi_direct)

    state = {
        **RUN_TOOLCHAINS,
        "task": "t",
        "workspace": "",
        "trace_id": "lf-trace-generic-1",
        "provider_env": {"FACTORY_ISOLATION": "none"},
    }
    config = {"node_name": "planner", "node_type": "agent", "model": "M-catalog", "provider_id": "compat_chat",
              "resolved_provider": _PINNED_PROVIDER, "resolved_engine": {"name": "pi"}}

    result = await run_cycle_node(state, run_id="r1", node_config=config)

    assert result.metadata is not None
    assert result.metadata["resolved_model"] == "M-catalog"
    assert result.metadata["resolved_provider"] == "compat_chat"
    assert result.metadata["total_tokens"] == 512
    assert result.metadata["total_turns"] == 2
    assert result.metadata["trace_id"] == "lf-trace-generic-1"
