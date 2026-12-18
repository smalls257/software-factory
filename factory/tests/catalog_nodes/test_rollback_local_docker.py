"""Unit tests for rollback_local_docker catalog node."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch
import subprocess as subprocess_module

import pytest

from factory.catalog_nodes.rollback_local_docker import (
    CATALOG_NODE, NODE_IMPL, REQUIRED_SECRETS,
)
from factory.state import FactoryState


@pytest.fixture(autouse=True)
def _operator_opted_this_project_in(monkeypatch):
    monkeypatch.setenv("FACTORY_HOST_DOCKER_PROJECTS", "p1")


def _state(prev_artifact: str | None,
           compose_path: str = "/var/factory/deploys/demo/docker-compose.yml") -> FactoryState:
    s = FactoryState(task="rollback", repo="o/r", project_id="p1")
    s.lifecycle_context = {
        "params": {"compose_path": compose_path},
        "secrets": {},
        "previous_artifact_ref": prev_artifact,
        "artifact_ref": "localhost:5500/demo:sha-bad",
    }
    return s


def test_descriptor_declares_artifact_ref_writeback_and_no_secrets():
    assert CATALOG_NODE.name == "rollback_local_docker"
    assert "artifact_ref" in CATALOG_NODE.declared_writes
    assert REQUIRED_SECRETS == []
    assert CATALOG_NODE.timeout_seconds == 600


def test_no_previous_artifact_fails_with_clear_error():
    out = asyncio.run(NODE_IMPL.run(_state(prev_artifact=None)))
    assert out.error is not None
    assert "previous_artifact_ref" in out.error


def test_missing_compose_path_fails():
    state = _state(prev_artifact="localhost:5500/demo:sha-good", compose_path="")
    out = asyncio.run(NODE_IMPL.run(state))
    assert out.error is not None
    assert "compose_path" in out.error


def test_happy_path_re_invokes_compose_with_previous_ref(tmp_path):
    compose_path = tmp_path / "demo" / "docker-compose.yml"
    state = _state(prev_artifact="localhost:5500/demo:sha-good",
                   compose_path=str(compose_path))

    proc_result = subprocess_module.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    with patch("factory.catalog_nodes.rollback_local_docker.subprocess.run",
               return_value=proc_result) as mock_run:
        out = asyncio.run(NODE_IMPL.run(state))

    assert out.error is None
    assert out.lifecycle_context["artifact_ref"] == "localhost:5500/demo:sha-good"
    assert compose_path.exists()
    assert "localhost:5500/demo:sha-good" in compose_path.read_text()
    args, _ = mock_run.call_args
    cmd = args[0]
    assert cmd == ["docker", "compose", "-f", str(compose_path), "up", "-d"]


def test_subprocess_failure_keeps_artifact_ref_unchanged():
    # On rollback failure, artifact_ref is NOT overwritten — operator needs to see
    # the artifact that was in play when the rollback itself failed.
    state = _state(prev_artifact="localhost:5500/demo:sha-good")
    proc_result = subprocess_module.CompletedProcess(args=[], returncode=1, stdout="", stderr="boom")
    with patch("factory.catalog_nodes.rollback_local_docker.subprocess.run",
               return_value=proc_result), \
         patch("factory.catalog_nodes.rollback_local_docker.os.makedirs"), \
         patch("builtins.open", MagicMock()):
        out = asyncio.run(NODE_IMPL.run(state))

    assert out.error is not None
    assert "boom" in out.error
    # artifact_ref must be the failed one, not the previous one
    assert (out.lifecycle_context or {}).get("artifact_ref") == "localhost:5500/demo:sha-bad"


def test_malformed_template_fails_with_clear_error():
    state = _state(
        prev_artifact="localhost:5500/demo:sha-good",
        compose_path="/tmp/test/docker-compose.yml",
    )
    # Inject a malformed template via params
    state.lifecycle_context["params"]["compose_template"] = (
        "services:\n  app:\n    image: {artifact_ref}\n    env: {unknown_placeholder}\n"
    )
    out = asyncio.run(NODE_IMPL.run(state))
    assert out.error is not None
    assert "placeholder" in out.error


def test_refuses_without_operator_opt_in_before_touching_the_daemon(monkeypatch, tmp_path):
    monkeypatch.delenv("FACTORY_HOST_DOCKER_PROJECTS")
    state = _state(prev_artifact="localhost:5500/demo:sha-good", compose_path=str(tmp_path / "c.yml"))
    with patch("factory.catalog_nodes.rollback_local_docker.subprocess.run") as run:
        out = asyncio.run(NODE_IMPL.run(state))
    assert "FACTORY_HOST_DOCKER_PROJECTS" in out.error
    run.assert_not_called()
    assert not (tmp_path / "c.yml").exists()


def test_refuses_a_compose_template_that_mounts_the_docker_socket(tmp_path):
    state = _state(prev_artifact="localhost:5500/demo:sha-good", compose_path=str(tmp_path / "c.yml"))
    state.lifecycle_context["params"]["compose_template"] = (
        "services:\n  app:\n    image: {artifact_ref}\n    user: '1000'\n    mem_limit: 1g\n"
        "    volumes: ['/var/run/docker.sock:/var/run/docker.sock']\n")
    with patch("factory.catalog_nodes.rollback_local_docker.subprocess.run") as run:
        out = asyncio.run(NODE_IMPL.run(state))
    assert "compose file refused" in out.error
    run.assert_not_called()
