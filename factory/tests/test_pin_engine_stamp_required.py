"""Violation prevented: Silent Fallback. A pin cut before engine stamping must stop the run with the requeue
message at setup, before a sandbox exists, and never be run on an engine guessed from its provider; an
unsupported engine/sandbox pairing stops the same way instead of surfacing later as a retried "not found"."""
import asyncio
import os

import pytest

from factory.cycle_input import LoopCycleInput
from factory.engines.types import EngineSupport, EngineToolchain
from factory.result import Ok
from factory.cycle_provider_env import NonRetryableCycleError
from factory.engines.support_check import engine_binaries, pinned_engine, require_run_supported, run_engine
from factory.generic_agent_setup import _pinned_env_or_raise
from factory.tests._pinned_provider_stubs import (
    CLI_PROVIDER, LOCAL_PROVIDER, agent_node, closure_of, loop_node, node_config,
)

_PI_TOOLCHAIN = EngineToolchain(version="1", home="/sbx/home", artifact_root="/sbx/home/a")
_CLI_SECOND = [agent_node("coder", LOCAL_PROVIDER, "m-local"), agent_node("reviewer", CLI_PROVIDER, "m-cli")]
_CLI_NESTED = [agent_node("coder", LOCAL_PROVIDER, "m-local"),
               loop_node("inner", [agent_node("deep", CLI_PROVIDER, "m-cli")])]


def _input(nodes):
    return LoopCycleInput(
        TaskId="t", RunId="r", PinId="p", ContentHash="h", CycleNumber=0,
        Closure=closure_of(nodes, sandbox_mode="docker"), Repo="o/r", RepoUrl="https://example.invalid/o/r.git",
        Description="d", ProviderEnvVars={"PI_MODEL": "m-local", "PI_PROVIDER": "compat_chat", "OPENAI_API_KEY": "k"},
    )


def test_initialize_cycle_state_stops_before_the_sandbox_is_created(monkeypatch):
    from factory import pipeline_setup

    monkeypatch.delenv("FACTORY_SANDBOX_MODE", raising=False)
    created: list[dict] = []
    monkeypatch.setattr(pipeline_setup, "create_sandbox", lambda **kw: created.append(kw) or ("c", "/w"))
    monkeypatch.setattr(pipeline_setup, "_sandbox_image", lambda _stack: "sandbox-python:test")
    monkeypatch.setattr(pipeline_setup, "engine_support", lambda *_a, **_k: Ok(EngineSupport("sandbox image sandbox-python:test", {"pi": _PI_TOOLCHAIN})))
    monkeypatch.setattr(pipeline_setup, "_run_registry", lambda: type("R", (), {"register": lambda s, r: None})())

    with pytest.raises(NonRetryableCycleError, match="declares engines"):
        asyncio.run(pipeline_setup.initialize_cycle_state(_input(_CLI_NESTED)))

    assert created == []
    assert "FACTORY_SANDBOX_MODE" not in os.environ  # a refused run leaves no mode behind for the next one


def _stamped(node: dict, engine: str) -> dict:
    return {**node, "config": {**node["config"], "resolved_engine": {"name": engine}}}


def test_the_run_follows_the_stamp_not_the_provider_family():
    """A pi-family provider stamped `cli` is a CLI agent: the pin decides."""
    nodes = [_stamped(agent_node("coder", LOCAL_PROVIDER, "m-local"), "cli")]

    assert run_engine(closure_of(nodes)) == "cli"


def test_a_stamp_beats_ambient_backend_switches(monkeypatch):
    monkeypatch.setenv("FACTORY_AGENT_BACKEND", "cli")
    monkeypatch.setenv("FACTORY_AUTH_MODE", "ambient_sso")
    nodes = [_stamped(agent_node("coder", CLI_PROVIDER, "m-cli"), "pi")]

    assert run_engine(closure_of(nodes)) == "pi"


def _unstamped(node: dict) -> dict:
    return {**node, "config": {**node["config"], "resolved_engine": None}}


_REQUEUE = "This run's pin predates engine stamping; requeue the task to cut a fresh pin."


@pytest.mark.parametrize("entry", [pinned_engine, engine_binaries, run_engine, require_run_supported])
def test_a_pin_without_resolved_engine_is_refused_with_the_requeue_message(entry):
    closure = closure_of([_unstamped(agent_node("coder", LOCAL_PROVIDER, "m-local"))])
    args = (EngineSupport("sandbox", {"pi": _PI_TOOLCHAIN}),) if entry is require_run_supported else ()

    with pytest.raises(NonRetryableCycleError, match="has no resolved_engine") as refusal:
        entry(closure, *args) if entry is not pinned_engine else entry(closure["nodes"][0])

    assert str(refusal.value).endswith(_REQUEUE)


def test_a_provider_family_is_never_read_as_an_engine_for_an_unstamped_pin():
    cli_family_pin = closure_of([_unstamped(agent_node("coder", CLI_PROVIDER, "m-cli"))])

    with pytest.raises(NonRetryableCycleError, match="has no resolved_engine"):
        run_engine(cli_family_pin)


def test_the_generic_agent_setup_refuses_an_unstamped_pin_with_the_same_message():
    config = {**node_config("coder", LOCAL_PROVIDER, "m-local"), "resolved_engine": None}

    with pytest.raises(NonRetryableCycleError) as refusal:
        _pinned_env_or_raise(config, "coder")

    assert str(refusal.value).endswith(_REQUEUE)


def test_a_missing_provider_still_gets_the_provider_pinning_message():
    config = {**node_config("coder", None, "m"), "resolved_engine": None}

    with pytest.raises(NonRetryableCycleError, match="predates provider pinning"):
        _pinned_env_or_raise(config, "coder")
