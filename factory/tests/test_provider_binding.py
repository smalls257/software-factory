"""Violation prevented: Silent Fallback. A pinned provider that is absent or unreachable
must be a named failure, not an empty env that lets another layer's engine run instead."""
from unittest.mock import MagicMock, patch

import httpx
import pytest

from factory.engines.selection import engine_of_env
from factory.provider_binding import (
    agent_env_overrides, resolve_model_binding_env,
    closure_agent_nodes, closure_egress_hosts, node_base_env, pinned_provider_env,
)
from factory.result import Err, Ok
from factory.tests._pinned_provider_stubs import (
    CLI_PROVIDER, LOCAL_PROVIDER, SECOND_LOCAL_PROVIDER, agent_node, closure_of, loop_node, node_config,
)


def test_pinned_env_comes_from_the_record_and_model():
    result = pinned_provider_env(node_config("a", LOCAL_PROVIDER, "m-local"))

    assert isinstance(result, Ok)
    assert result.value["PI_MODEL"] == "m-local"
    assert result.value["PI_PROVIDER"] == "compat_chat"
    assert result.value["OPENAI_API_KEY"] == "local"
    assert result.value["PI_CONTEXT_WINDOW"] == "262144"


def test_missing_record_is_an_err_not_an_empty_env():
    assert isinstance(pinned_provider_env(node_config("a", None, "m")), Err)


def test_agent_nodes_include_nested_loops():
    nested = loop_node("inner", [agent_node("b", LOCAL_PROVIDER, "m")])
    closure = closure_of([agent_node("a", LOCAL_PROVIDER, "m"), nested])

    assert [n["name"] for n in closure_agent_nodes(closure)] == ["a", "b"]


def test_egress_hosts_union_across_nested_loops_sorted():
    nested = loop_node("inner", [agent_node("b", SECOND_LOCAL_PROVIDER, "m")])
    closure = closure_of([agent_node("a", LOCAL_PROVIDER, "m"), nested])

    assert closure_egress_hosts(closure) == ["llama.lan:8081", "other.lan:9000"]


def test_egress_hosts_skip_providers_without_a_url():
    closure = closure_of([agent_node("a", CLI_PROVIDER, "m")])

    assert closure_egress_hosts(closure) == []


def test_node_base_env_drops_ambient_provider_keys_only():
    base = node_base_env({"OPENAI_API_KEY": "x", "ANTHROPIC_API_KEY": "y", "PI_MODEL": "m", "PATH": "/bin"})

    assert base == {"PATH": "/bin"}


def _response(status: int, payload: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = payload or {}
    return resp


def test_provider_lookup_500_is_an_err():
    with patch("httpx.get", return_value=_response(500)):
        result = resolve_model_binding_env({"provider_id": "p", "model": "m"})

    assert isinstance(result, Err)


def test_provider_lookup_transport_error_is_an_err():
    with patch("httpx.get", side_effect=httpx.ConnectError("down")):
        assert isinstance(agent_env_overrides("coder"), Err)


def test_provider_lookup_404_is_empty_overrides():
    with patch("httpx.get", return_value=_response(404)):
        assert resolve_model_binding_env({"provider_id": "p", "model": "m"}) == Ok({})
        assert agent_env_overrides("coder") == Ok({})


def test_baked_role_path_raises_on_lookup_failure(monkeypatch):
    from factory.cycle_provider_env import NonRetryableCycleError
    from factory.nodes._shared import build_role_env

    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Err("HTTP 500"))

    with pytest.raises(NonRetryableCycleError, match="HTTP 500"):
        build_role_env("coder", {})


# ---- engine-aware provider env (design D3, S5) ----

import json  # noqa: E402
from pathlib import Path  # noqa: E402

_ENGINE_FIXTURES = Path(__file__).parent / "fixtures" / "engine_contract"


def _pinned(engine: str, provider: dict | None = None) -> dict:
    record = json.loads((_ENGINE_FIXTURES / "provider_both_engines.json").read_text())
    return {"node_name": "coder", "model": "local-model", "resolved_provider": provider or record,
            "resolved_engine": {"name": engine}}


def test_engine_env_layers_the_common_variables_then_the_engine_block():
    from factory.provider_binding import engine_env
    provider = {**_pinned("pi")["resolved_provider"], "env_vars": {"LLM_REQUEST_TIMEOUT": "600", "LLM_API_KEY": "common"}}

    env = engine_env(_pinned("pi", provider), "pi").value

    assert env["LLM_REQUEST_TIMEOUT"] == "600"
    assert env["LLM_API_KEY"] == "local"  # the engine block wins over the common value
    assert env["PI_PROVIDER"] == "compat_chat" and env["PI_MODEL"] == "local-model"
    assert "CLI_BASE_URL" not in env


def test_the_cli_binary_name_comes_from_the_pinned_block():
    env = pinned_provider_env(_pinned("cli")).value

    assert env["FACTORY_ENGINE_BIN"] == "cli-agent"
    assert engine_of_env(env) == "cli" and env["CLI_BASE_URL"] == "http://llm.test:8080"


def test_a_cli_block_without_a_binary_name_is_an_err_not_a_default():
    pin = _pinned("cli")
    pin["resolved_provider"]["engines"]["cli"].pop("bin")

    result = pinned_provider_env(pin)

    assert isinstance(result, Err) and "bin" in result.error


def test_a_provider_that_does_not_serve_the_engine_is_an_err_naming_both():
    pin = _pinned("cli")
    del pin["resolved_provider"]["engines"]["cli"]

    result = pinned_provider_env(pin)

    assert isinstance(result, Err)
    assert "'local-llama'" in result.error and "'cli'" in result.error and "'coder'" in result.error


def test_egress_hosts_include_the_chosen_engine_blocks_urls():
    node = {"kind": "agent", "name": "coder", "config": {
        "resolved_provider": _pinned("cli")["resolved_provider"], "resolved_engine": {"name": "cli"}}}
    pi_node = {**node, "config": {**node["config"], "resolved_engine": {"name": "pi"}}}
    # Block URLs sit under engine-specific names, so give the block the key the allowlist reads.
    for n, engine in ((node, "cli"), (pi_node, "pi")):
        n["config"]["resolved_provider"]["engines"][engine]["env_vars"]["PI_BASE_URL"] = f"http://{engine}.test/v1"

    assert closure_egress_hosts(closure_of([node])) == ["cli.test:80"]
    assert closure_egress_hosts(closure_of([pi_node])) == ["pi.test:80"]


def test_node_base_env_drops_the_engine_keys_so_a_worker_cannot_forge_a_stamp():
    assert node_base_env({"FACTORY_ENGINE": "cli", "FACTORY_ENGINE_BIN": "x", "PATH": "/bin"}) == {"PATH": "/bin"}
