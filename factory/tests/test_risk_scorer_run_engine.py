"""The risk scorer runs on the run's engine (design D1, O1).

Live run 2026-12-16: a Codespace run on the CLI engine reached the risk scorer, whose
environment-based choice launched pi inside the Codespace; the Codespace has no pi toolchain,
so writing pi's model config failed and the run crashed after the PR was approved.
"""

from __future__ import annotations

import pytest

from factory import provider_binding
from factory.cycle_provider_env import NonRetryableCycleError
from factory.engines import support_check
from factory.engines.selection import ENGINE_BIN_KEY, ENGINE_STAMP_KEY, engine_from_environment, engine_of_env
from factory.nodes import score_pull_request_risk as node
from factory.result import Err, Ok

PROVIDER = {
    "id": "local-model", "agent_provider": "compat_chat", "env_vars": {"COMMON": "1"},
    "engines": {
        "pi": {"env_vars": {"LLM_BASE_URL": "http://m:1"}, "provider_family": "compat_chat"},
        "cli": {"env_vars": {"CLI_BASE_URL": "http://m:1"}, "bin": "cli-agent"},
    },
}


def _registry(responses):
    return lambda path: responses.get(path, Ok(None))


def test_the_role_gets_its_providers_block_for_the_run_engine(monkeypatch):
    monkeypatch.setattr(provider_binding, "_get_json", _registry(
        {"/agents/pull_request_risk_scorer/model-binding": Ok({"role": "pull_request_risk_scorer", "model": "m1", "provider": PROVIDER})}))

    env = provider_binding.role_engine_env("pull_request_risk_scorer", "cli").value

    assert engine_of_env(env) == "cli" and env[ENGINE_BIN_KEY] == "cli-agent"
    assert env["CLI_BASE_URL"] == "http://m:1" and env["COMMON"] == "1" and env["PI_MODEL"] == "m1"
    assert engine_from_environment({"PI_PROVIDER": "compat_chat", **env}, lambda: False) == "cli"


def test_an_unbound_role_is_refused_by_name(monkeypatch):
    monkeypatch.setattr(provider_binding, "_get_json", _registry({}))

    assert "bound to no provider" in provider_binding.role_engine_env("pull_request_risk_scorer", "pi").error


def test_a_provider_without_the_run_engines_block_stops_the_scorer(monkeypatch):
    lacking = {**PROVIDER, "engines": {"pi": PROVIDER["engines"]["pi"]}}
    monkeypatch.setattr(node, "build_role_env", lambda role, state: {"PI_PROVIDER": "compat_chat"})
    monkeypatch.setattr(node, "role_engine_env", lambda role, engine: provider_binding._stamped(
        provider_binding.engine_env({"node_name": role, "resolved_provider": lacking}, engine), engine))

    with pytest.raises(NonRetryableCycleError, match="does not serve engine 'cli'"):
        node._risk_scorer_env({"run_engine": "cli"})


def test_without_a_run_engine_the_scorer_keeps_its_environment_choice(monkeypatch):
    monkeypatch.setattr(node, "build_role_env", lambda role, state: {"PI_PROVIDER": "compat_chat"})
    monkeypatch.setattr(node, "role_engine_env", lambda role, engine: Err("must not be asked"))

    assert node._risk_scorer_env({}) == {"PI_PROVIDER": "compat_chat"}


def _agent(engine):
    return {"type": "agent", "name": f"a-{engine}", "config": {"resolved_engine": {"name": engine}}}


def test_the_run_engine_is_the_one_engine_its_agents_were_pinned_to(monkeypatch):
    monkeypatch.setattr(support_check, "closure_agent_nodes", lambda closure: closure["nodes"])

    assert support_check.run_engine({"nodes": [_agent("cli"), _agent("cli")]}) == "cli"
    assert support_check.run_engine({"nodes": []}) is None
    with pytest.raises(NonRetryableCycleError, match="one engine per run"):
        support_check.run_engine({"nodes": [_agent("cli"), _agent("pi")]})


def test_the_scorer_runs_on_the_run_toolchain_inside_a_sandbox_and_needs_none_locally():
    from factory.nodes.score_pull_request_risk import _risk_scorer_toolchain
    from factory.tests._engine_toolchains import PI_TOOLCHAIN, RUN_TOOLCHAINS

    sandboxed = {**RUN_TOOLCHAINS, "container_id": "c1"}

    assert _risk_scorer_toolchain(sandboxed, {ENGINE_STAMP_KEY: "pi"}) == PI_TOOLCHAIN
    assert _risk_scorer_toolchain({**RUN_TOOLCHAINS, "container_id": None}, {ENGINE_STAMP_KEY: "pi"}) is None
