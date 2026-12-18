"""Unit tests for deploy_to_local_docker catalog node."""

from __future__ import annotations

import asyncio
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from factory.catalog_nodes.deploy_to_local_docker import (
    CATALOG_NODE, NODE_IMPL, REQUIRED_SECRETS,
)
from factory.state import FactoryState


@pytest.fixture(autouse=True)
def _operator_opted_this_project_in(monkeypatch):
    monkeypatch.setenv("FACTORY_HOST_DOCKER_PROJECTS", "p1")


_BASE_PARAMS = {
    "compose_path": "/var/factory/deploys/demo/docker-compose.yml",
    "url": "http://localhost:18080",
}


def _state(params: dict | None = None, artifact_ref: str | None = "localhost:5500/demo:sha-abc") -> FactoryState:
    s = FactoryState(task="deploy", repo="o/r", project_id="p1")
    ctx: dict = {"params": params if params is not None else _BASE_PARAMS, "secrets": {}}
    if artifact_ref is not None:
        ctx["artifact_ref"] = artifact_ref
    s.lifecycle_context = ctx
    return s


def test_descriptor_declares_writes_and_no_secrets():
    assert CATALOG_NODE.name == "deploy_to_local_docker"
    assert "artifact_ref" in CATALOG_NODE.declared_writes
    assert "previous_artifact_ref" in CATALOG_NODE.declared_writes
    assert "deployed_url" in CATALOG_NODE.declared_writes
    assert CATALOG_NODE.timeout_seconds == 600
    assert REQUIRED_SECRETS == []


def test_missing_artifact_ref_fails_with_clear_error():
    out = asyncio.run(NODE_IMPL.run(_state(artifact_ref=None)))
    assert out.error is not None
    assert "artifact_ref" in out.error


def test_missing_compose_path_fails_with_clear_error():
    out = asyncio.run(NODE_IMPL.run(_state(params={"url": "http://localhost:18080"})))
    assert out.error is not None
    assert "compose_path" in out.error


def test_validation_failure_preserves_artifact_ref():
    state = _state(params={"url": "http://localhost:18080"})  # missing compose_path
    out = asyncio.run(NODE_IMPL.run(state))
    assert out.error is not None
    assert (out.lifecycle_context or {}).get("artifact_ref") == "localhost:5500/demo:sha-abc"


def test_happy_path_writes_compose_and_runs_up_d(tmp_path):
    compose_path = tmp_path / "demo" / "docker-compose.yml"
    state = _state(params={
        "compose_path": str(compose_path),
        "url": "http://localhost:18080",
    })

    proc_result = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    with patch("factory.catalog_nodes.deploy_to_local_docker.subprocess.run",
               return_value=proc_result) as mock_run:
        out = asyncio.run(NODE_IMPL.run(state))

    assert out.error is None
    ctx = out.lifecycle_context or {}
    assert ctx["artifact_ref"] == "localhost:5500/demo:sha-abc"
    assert ctx["previous_artifact_ref"] == "localhost:5500/demo:sha-abc"
    assert ctx["deployed_url"] == "http://localhost:18080"
    assert compose_path.exists()
    rendered = compose_path.read_text()
    assert "localhost:5500/demo:sha-abc" in rendered
    args, _ = mock_run.call_args
    cmd = args[0]
    assert cmd[:3] == ["docker", "compose", "-f"]
    assert cmd[3] == str(compose_path)
    assert cmd[-2:] == ["up", "-d"]


def test_subprocess_failure_sets_state_error():
    state = _state()
    proc_result = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="docker: daemon not running")
    with patch("factory.catalog_nodes.deploy_to_local_docker.subprocess.run",
               return_value=proc_result), \
         patch("factory.catalog_nodes.deploy_to_local_docker.os.makedirs"), \
         patch("builtins.open", MagicMock()):
        out = asyncio.run(NODE_IMPL.run(state))

    assert out.error is not None
    assert "daemon not running" in out.error
    assert (out.lifecycle_context or {}).get("artifact_ref") == "localhost:5500/demo:sha-abc"


def test_compose_path_with_spaces_is_handled():
    from factory.catalog_nodes.deploy_to_local_docker import DeployToLocalDocker
    cmd = DeployToLocalDocker._compose_command("/opt/app dir/compose.yml")
    assert cmd == ["docker", "compose", "-f", "/opt/app dir/compose.yml", "up", "-d"]


def test_malformed_template_fails_with_clear_error():
    state = _state(params={
        "compose_path": "/tmp/test/docker-compose.yml",
        "compose_template": "services:\n  app:\n    image: {artifact_ref}\n    env: {unknown_placeholder}\n",
    })
    out = asyncio.run(NODE_IMPL.run(state))
    assert out.error is not None
    assert "placeholder" in out.error
