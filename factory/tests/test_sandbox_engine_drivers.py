"""Each driver exposes the same `engine_support` surface (FACTORY-ROOT-R006)."""
import inspect
import subprocess

import pytest

from factory.agent_workspace import codespaces, dispatcher, docker, local
from factory.result import Err, Ok

_DRIVERS = [docker, codespaces, local]


def test_every_driver_has_the_same_engine_support_signature():
    signatures = {str(inspect.signature(driver.engine_support)) for driver in _DRIVERS}
    assert len(signatures) == 1


def test_dispatcher_forwards_to_the_named_mode_without_touching_the_environment(monkeypatch):
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "local")
    result = dispatcher.engine_support(None, {}, mode="codespaces")
    assert isinstance(result, Ok) and set(result.value.toolchains) == {"cli"}


def test_codespaces_declares_cli_only():
    assert set(codespaces.engine_support(None, {}).value.toolchains) == {"cli"}


def test_docker_without_an_image_is_an_err():
    assert isinstance(docker.engine_support(None, {}), Err)


def test_docker_pulls_once_when_the_image_is_not_local(monkeypatch):
    calls = []

    def fake_run(argv, **_kw):
        calls.append(argv[:2])
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="no such image")

    monkeypatch.setattr(docker.subprocess, "run", fake_run)
    result = docker.engine_support("img:1", {})
    assert isinstance(result, Err) and "not available locally" in result.error
    assert calls.count(["docker", "pull"]) == 1


def test_local_declares_a_probed_binary(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/bin/{name}")
    assert "pi" in local.engine_support(None, {"pi": "pi"}).value.toolchains
