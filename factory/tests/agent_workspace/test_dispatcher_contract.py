"""The dispatcher is the seam between the Temporal activity and the sandbox impls.

PH2 threaded egress_allowlist from the call site to docker.create_sandbox but
skipped this seam, so every repo-backed run raised TypeError while 40 sandbox
tests stayed green. These tests fail on signature drift at the seam itself.
"""
import inspect

import pytest

from factory.agent_workspace import dispatcher
from factory.agent_workspace import docker as docker_impl


def test_dispatcher_accepts_every_docker_keyword():
    dispatcher_params = set(inspect.signature(dispatcher.create_sandbox).parameters)
    docker_params = set(inspect.signature(docker_impl.create_sandbox).parameters)
    missing = docker_params - dispatcher_params
    assert not missing, f"dispatcher.create_sandbox cannot forward: {sorted(missing)}"


def test_dispatcher_forwards_egress_allowlist_in_docker_mode(monkeypatch):
    captured = {}

    def fake_create_sandbox(repo_url, branch, env_vars, **kwargs):
        captured.update(kwargs)
        return ("cid", "/ws")

    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "docker")
    monkeypatch.setattr(docker_impl, "create_sandbox", fake_create_sandbox)

    dispatcher.create_sandbox(
        repo_url="https://example.invalid/r.git",
        branch="main",
        env_vars={},
        image="software-factory-sandbox-dotnet:latest",
        run_id="run-1",
        egress_allowlist=["llm.internal.example.com"],
    )

    assert captured["egress_allowlist"] == ["llm.internal.example.com"]


def test_local_mode_refuses_an_egress_allowlist(monkeypatch):
    # Local mode has no egress sidecar. Accepting an allowlist and ignoring it
    # would report a perimeter that does not exist.
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "local")
    with pytest.raises(ValueError, match="egress allowlist"):
        dispatcher.create_sandbox(
            repo_url="https://example.invalid/r.git",
            branch="main",
            env_vars={},
            run_id="run-1",
            egress_allowlist=["llm.internal.example.com"],
        )


from factory.agent_workspace._envelope import build_egress_allowlist


def test_allowlist_is_only_the_provider_host():
    extras = build_egress_allowlist({"PI_BASE_URL": "https://llm.internal.example.com/v1"})
    assert extras == ["llm.internal.example.com:443"]


def test_allowlist_is_empty_without_a_provider_host():
    assert build_egress_allowlist({}) == []
    assert build_egress_allowlist(None) == []


def test_a_malformed_provider_host_raises_rather_than_being_dropped():
    # A dropped-and-logged bad host silently narrows the perimeter and the run
    # fails later with an unexplained network error.
    with pytest.raises(ValueError, match="not a bare hostname"):
        build_egress_allowlist({"PI_BASE_URL": "https://10.0.0.5:8080/v1"})


def test_the_shipped_default_provider_config_produces_a_working_allowlist():
    # context-service/migrations/034_local_llama_neutral_base_url.sql sets the
    # committed default local-llama provider to exactly these two keys. A
    # single-label host like "localhost" is a legitimate deployment value, not
    # a malformation — rejecting it would hard-fail every repo-backed run on
    # the repo's own out-of-the-box config.
    shipped_default = {
        "OPENAI_HOST": "http://localhost:8089",
        "OPENAI_BASE_URL": "http://localhost:8089/v1",
    }
    assert build_egress_allowlist(shipped_default) == ["localhost:8089"]
