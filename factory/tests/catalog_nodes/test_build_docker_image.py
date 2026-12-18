from __future__ import annotations
import asyncio
import subprocess
from unittest.mock import patch

from factory.catalog_nodes.build_docker_image import (
    CATALOG_NODE, NODE_IMPL, REQUIRED_SECRETS,
)
import pytest

from factory.state import FactoryState


@pytest.fixture(autouse=True)
def _operator_opted_this_project_in(monkeypatch):
    monkeypatch.setenv("FACTORY_HOST_DOCKER_PROJECTS", "p1")


def _state(params: dict) -> FactoryState:
    s = FactoryState(task="build", repo="o/r", project_id="p1")
    s.lifecycle_context = {"params": params, "commit_sha": "abc123"}
    return s


def test_descriptor_writes_artifact_ref():
    assert "artifact_ref" in CATALOG_NODE.declared_writes


def test_happy_path_builds_and_writes_artifact_ref():
    with patch("factory.catalog_nodes.build_docker_image.subprocess.run") as mrun:
        mrun.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        out = asyncio.run(NODE_IMPL.run(_state({
            "context_path": ".",
            "registry": "localhost:5000",
            "image": "bookshelf",
        })))
    assert out.lifecycle_context["artifact_ref"] == "localhost:5000/bookshelf:sha-abc123"
    assert out.error is None
    subcommands = [call.args[0][1] for call in mrun.call_args_list]
    assert "build" in subcommands
    assert "push" in subcommands


def test_missing_required_param_fails_fast():
    out = asyncio.run(NODE_IMPL.run(_state({"image": "x"})))  # no registry
    assert "registry" in (out.error or "")


def test_build_failure_propagates_error():
    with patch("factory.catalog_nodes.build_docker_image.subprocess.run") as mrun:
        mrun.return_value = subprocess.CompletedProcess(args=[], returncode=2, stdout="", stderr="boom")
        out = asyncio.run(NODE_IMPL.run(_state({
            "context_path": ".",
            "registry": "localhost:5000",
            "image": "bookshelf",
        })))
    assert "boom" in (out.error or "")
    assert "artifact_ref" not in (out.lifecycle_context or {})


def test_login_failure_sets_error_without_artifact_ref():
    state = _state({
        "context_path": ".",
        "registry": "localhost:5000",
        "image": "bookshelf",
    })
    # Inject the credentials that trigger the login branch.
    state.lifecycle_context["secrets"] = {
        "REGISTRY_USER": "u", "REGISTRY_PASSWORD": "p",
    }
    with patch("factory.catalog_nodes.build_docker_image.subprocess.run") as mrun:
        mrun.return_value = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="bad creds")
        out = asyncio.run(NODE_IMPL.run(state))
    assert "bad creds" in (out.error or "")
    assert "artifact_ref" not in (out.lifecycle_context or {})


def test_push_failure_sets_error_without_artifact_ref():
    call_count = {"n": 0}
    def fake_run(*args, **kwargs):
        call_count["n"] += 1
        # First call (build) succeeds; second call (push) fails.
        rc = 0 if call_count["n"] == 1 else 1
        stderr = "" if rc == 0 else "push denied"
        return subprocess.CompletedProcess(args=[], returncode=rc, stdout="", stderr=stderr)
    with patch("factory.catalog_nodes.build_docker_image.subprocess.run",
               side_effect=fake_run):
        out = asyncio.run(NODE_IMPL.run(_state({
            "context_path": ".",
            "registry": "localhost:5000",
            "image": "bookshelf",
        })))
    assert "push denied" in (out.error or "")
    assert "artifact_ref" not in (out.lifecycle_context or {})


import respx
from httpx import Response

_ORCH = "http://localhost:5085"


def test_ghcr_registry_uses_runtime_minted_credentials(monkeypatch):
    """When the registry is ghcr.io the node uses a token minted from the worker's own
    GitHub identity as the docker-login password."""
    from factory.catalog_nodes import _github_client
    monkeypatch.setattr(_github_client, "get_installation_token", lambda *a, **kw: "ghs_runtime")
    state = _state({
        "context_path": ".",
        "registry": "ghcr.io/o/r",
        "image": "bookshelf",
    })
    state.lifecycle_context["orchestrator_url"] = _ORCH

    captured: list[tuple[list[str], str | None]] = []

    def fake_run(cmd, *args, **kwargs):
        captured.append((cmd, kwargs.get("input")))
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    with patch("factory.catalog_nodes.build_docker_image.subprocess.run", side_effect=fake_run):
        out = asyncio.run(NODE_IMPL.run(state))

    assert out.lifecycle_context["artifact_ref"] == "ghcr.io/o/r/bookshelf:sha-abc123"
    login_calls = [c for c, _ in captured if c[:2] == ["docker", "login"]]
    assert login_calls, "expected docker login to fire for ghcr.io"
    assert "x-access-token" in login_calls[0]
    login_password = next(pw for cmd, pw in captured if cmd[:2] == ["docker", "login"])
    assert login_password == "ghs_runtime"


def test_non_local_registry_without_creds_warns_but_continues(caplog):
    """An operator who forgets REGISTRY_USER/PASSWORD for a remote registry must
    not silently push anonymously. The node continues (docker decides whether
    anonymous push is accepted) but emits a warning so misconfig is visible."""
    state = _state({
        "context_path": ".",
        "registry": "private-registry.example.com",
        "image": "bookshelf",
    })
    with patch("factory.catalog_nodes.build_docker_image.subprocess.run") as mrun, \
         caplog.at_level("WARNING", logger="factory.catalog_nodes.build_docker_image"):
        mrun.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        asyncio.run(NODE_IMPL.run(state))
    assert any("private-registry.example.com" in r.message for r in caplog.records), \
        "expected a warning naming the registry"
    # docker login must NOT fire — no creds.
    login_calls = [call for call in mrun.call_args_list if call.args[0][:2] == ["docker", "login"]]
    assert not login_calls, "no creds means no login attempt"


def test_localhost_registry_without_creds_does_not_warn(caplog):
    """The insecure-registry dev path is intentional — no warning, no login."""
    state = _state({
        "context_path": ".",
        "registry": "localhost:5000",
        "image": "bookshelf",
    })
    with patch("factory.catalog_nodes.build_docker_image.subprocess.run") as mrun, \
         caplog.at_level("WARNING", logger="factory.catalog_nodes.build_docker_image"):
        mrun.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        asyncio.run(NODE_IMPL.run(state))
    assert not [r for r in caplog.records if r.levelname == "WARNING"], \
        "localhost registry is an intentional insecure-dev case — no warning expected"
