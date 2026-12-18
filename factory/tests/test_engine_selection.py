"""Violation prevented: Distributed Monolith / Silent Fallback. A stamped node's engine comes from its
pin alone; ambient switches change nothing, and a bad or missing stamp is named, never defaulted."""
import json
import logging
from pathlib import Path

import pytest

from factory.engines.selection import pinned_engine_stamp
from factory import agent_backend
from factory.engines import ENGINE_NAMES, engine_env, engine_for_node
from factory.engines.selection import engine_from_environment
from factory.provider_binding import pinned_provider_env
from factory.result import Err, Ok
from factory.tests._pinned_provider_stubs import CLI_PROVIDER, LOCAL_PROVIDER, node_config

_FIXTURES = Path(__file__).parent / "fixtures" / "engine_contract"
_AMBIENT = {"FACTORY_AGENT_BACKEND": "cli", "FACTORY_AUTH_MODE": "ambient_sso", "PI_PROVIDER": "cli-family"}


def _stamped_pin_node() -> dict:
    config = json.loads((_FIXTURES / "pin_agent_node.json").read_text())["config"]
    return {"node_name": "coder", "model": config["model"], "resolved_provider": config["resolved_provider"],
            "resolved_engine": pinned_engine_stamp(config)}


def _on_engine(name: str) -> dict:
    return {**_stamped_pin_node(), "resolved_engine": {"name": name}}


@pytest.mark.parametrize("engine", ENGINE_NAMES)
def test_the_stamp_decides_the_engine(engine):
    assert engine_for_node(_on_engine(engine)) == Ok(engine)


@pytest.mark.parametrize("stamp", [{"name": "gpt"}, {}, "cli"])
def test_an_unknown_stamp_is_an_err_naming_the_node(stamp):
    result = engine_for_node({**_stamped_pin_node(), "resolved_engine": stamp})

    assert isinstance(result, Err) and "coder" in result.error


@pytest.mark.parametrize("engine", ENGINE_NAMES)
def test_ambient_switches_do_not_change_a_stamped_nodes_engine(monkeypatch, engine):
    for key, value in _AMBIENT.items():
        monkeypatch.setenv(key, value)
    env = pinned_provider_env(_on_engine(engine)).value

    assert engine_for_node(_on_engine(engine)) == Ok(engine)
    assert agent_backend.should_use_cli_engine({**env, **_AMBIENT, "FACTORY_ENGINE": engine}) is (engine == "cli")


def test_a_pin_without_a_stamp_is_an_err_never_a_guess_from_the_provider():
    for provider in (CLI_PROVIDER, LOCAL_PROVIDER):
        result = engine_for_node({**node_config("n", provider, "m"), "resolved_engine": None})

        assert isinstance(result, Err) and "no resolved_engine" in result.error


def test_an_unstamped_env_is_refused_rather_than_judged_by_its_provider_family():
    with pytest.raises(ValueError, match="FACTORY_ENGINE"):
        agent_backend.should_use_cli_engine({"PI_PROVIDER": "cli-family"})


def test_a_stamped_pin_never_logs_the_legacy_bridge(caplog):
    with caplog.at_level(logging.WARNING):
        engine_for_node(_on_engine("pi"))

    assert not [r for r in caplog.records if getattr(r, "engine_source", None)]


def test_the_engine_interface_is_implemented_not_stubbed():
    assert engine_env(_on_engine("pi"), "pi").value["PI_PROVIDER"] == "compat_chat"


def test_every_engine_id_has_a_runner_in_both_dispatch_tables():
    assert set(agent_backend._ROLE_RUNNERS) == set(ENGINE_NAMES)
    assert set(agent_backend._DIRECT_RUNNERS) == set(ENGINE_NAMES)


@pytest.mark.parametrize("engine", ENGINE_NAMES)
def test_direct_dispatch_runs_the_stamped_engine_whatever_the_ambient_env(monkeypatch, engine):
    ran: list[str] = []
    monkeypatch.setattr(agent_backend, "_DIRECT_RUNNERS", {name: (lambda n: lambda **call: ran.append(n))(name)
                                                           for name in ENGINE_NAMES})

    agent_backend.dispatch_direct_agent(system_prompt="s", task_prompt="t", workspace="/w",
                                        env={**_AMBIENT, "FACTORY_ENGINE": engine})

    assert ran == [engine]


def test_role_dispatch_keeps_the_environment_based_choice(monkeypatch):
    ran: list[str] = []
    monkeypatch.setattr(agent_backend, "_ROLE_RUNNERS", {name: (lambda n: lambda *a, **call: ran.append(n))(name)
                                                         for name in ENGINE_NAMES})

    agent_backend.dispatch_role_agent("r", {}, container_id=None, workspace="/w", env={"FACTORY_AGENT_BACKEND": "cli"})

    assert ran == ["cli"]


def test_the_environment_based_selection_has_one_caller():
    """It reads ambient switches, so only the risk scorer's recipe dispatch may use it."""
    root = Path(agent_backend.__file__).parent
    users = sorted(p.name for p in root.rglob("*.py")
                   if "tests" not in p.parts and "engine_from_environment" in p.read_text())

    assert users == ["agent_backend.py", "score_pull_request_risk.py", "selection.py"]
    assert engine_from_environment({"FACTORY_AGENT_BACKEND": "pi"}, lambda: False) == "pi"


def test_a_stale_backend_spelling_is_refused_not_run_on_the_other_engine(monkeypatch):
    monkeypatch.setattr(agent_backend, "_backend", None)
    monkeypatch.setenv("FACTORY_AGENT_BACKEND", "a-retired-spelling")

    with pytest.raises(ValueError, match="not an engine id"):
        agent_backend.get_backend()
