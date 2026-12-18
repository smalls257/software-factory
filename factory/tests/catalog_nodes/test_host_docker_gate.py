"""F-20: nodes that build or run agent-written images on the host daemon need an operator opt-in and a bounded compose file."""
import asyncio
from unittest.mock import patch

import pytest

from factory.catalog_nodes._host_docker_gate import (
    HOST_DOCKER_PROJECTS_ENV, compose_violations, require_project_opt_in,
)
from factory.catalog_nodes.build_docker_image import NODE_IMPL as BUILD
from factory.catalog_nodes.deploy_to_local_docker import NODE_IMPL as DEPLOY
from factory.state import FactoryState

SAFE = """\
services:
  app:
    image: demo:1
    user: "65534:65534"
    mem_limit: 512m
"""


def _state(project_id=None, params=None):
    state = FactoryState(task="t", repo="o/r", project_id=project_id)
    state.lifecycle_context = {"params": params or {}, "artifact_ref": "demo:1"}
    return state


def test_refused_by_default(monkeypatch):
    monkeypatch.delenv(HOST_DOCKER_PROJECTS_ENV, raising=False)
    assert HOST_DOCKER_PROJECTS_ENV in require_project_opt_in(_state("p1"))


def test_a_listed_project_is_allowed_and_an_unlisted_one_is_not(monkeypatch):
    monkeypatch.setenv(HOST_DOCKER_PROJECTS_ENV, "p1, p2")
    assert require_project_opt_in(_state("p2")) is None
    assert require_project_opt_in(_state("p3")) is not None
    assert require_project_opt_in(_state(None)) is not None


def test_a_wildcard_is_not_an_opt_in(monkeypatch):
    monkeypatch.setenv(HOST_DOCKER_PROJECTS_ENV, "*")
    assert require_project_opt_in(_state("p1")) is not None


def test_both_nodes_refuse_an_unlisted_run_before_touching_docker(monkeypatch):
    monkeypatch.delenv(HOST_DOCKER_PROJECTS_ENV, raising=False)
    params = {"context_path": ".", "registry": "r", "image": "i", "compose_path": "/tmp/x/c.yml"}
    with patch("subprocess.run") as run:
        built = asyncio.run(BUILD.run(_state("p1", params)))
        deployed = asyncio.run(DEPLOY.run(_state("p1", params)))
    assert HOST_DOCKER_PROJECTS_ENV in built.error and HOST_DOCKER_PROJECTS_ENV in deployed.error
    run.assert_not_called()


def test_a_bounded_compose_file_passes():
    assert compose_violations(SAFE) == []


@pytest.mark.parametrize("fragment,reason", [
    ("    privileged: true\n", "privileged"),
    ("    network_mode: host\n", "host namespace"),
    ("    pid: host\n", "host namespace"),
    ("    cap_add: [SYS_ADMIN]\n", "cap_add"),
    ("    volumes:\n      - /var/run/docker.sock:/var/run/docker.sock\n", "host path"),
    ("    volumes:\n      - ./data:/data\n", "host path"),
    ("    volumes:\n      - {type: bind, source: /etc, target: /e}\n", "host path"),
    ("    devices: [/dev/sda]\n", "devices"),
])
def test_host_reaching_compose_options_are_refused(fragment, reason):
    assert any(reason in v for v in compose_violations(SAFE + fragment))


def test_a_root_or_unset_user_and_a_missing_memory_limit_are_refused():
    violations = compose_violations("services:\n  app:\n    image: demo:1\n")
    assert any("non-root" in v for v in violations) and any("memory limit" in v for v in violations)
    assert any("non-root" in v for v in compose_violations(SAFE.replace('"65534:65534"', "root")))


def test_a_named_volume_is_not_a_host_mount():
    assert compose_violations(SAFE + "    volumes:\n      - data:/data\n") == []


def test_garbage_is_refused_not_ignored():
    assert compose_violations("services: [") and compose_violations("{}")


def test_deploy_refuses_a_loop_template_that_mounts_the_docker_socket(monkeypatch, tmp_path):
    monkeypatch.setenv(HOST_DOCKER_PROJECTS_ENV, "p1")
    template = SAFE.replace("demo:1", "{artifact_ref}") + "    volumes:\n      - /var/run/docker.sock:/s\n"
    params = {"compose_path": str(tmp_path / "c.yml"), "compose_template": template}
    with patch("subprocess.run") as run:
        out = asyncio.run(DEPLOY.run(_state("p1", params)))
    assert "compose file refused" in out.error and "host path" in out.error
    run.assert_not_called()
    assert not (tmp_path / "c.yml").exists()
