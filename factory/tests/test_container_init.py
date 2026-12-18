"""Every container that spawns subprocesses runs an init as PID 1.

Without one, PID 1 is the service process (or `tail -f /dev/null` in a
sandbox), which never reaps orphans: a SIGKILLed child reparented to it stays
a zombie. Zombies count toward a container's pids limit, accumulate in
long-running services, and keep killpg(pgid, 0) succeeding, so
isolation.bounded_run would warn about groups that are in fact dead.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from factory.agent_workspace import docker as sandbox_docker

_REPO = Path(__file__).resolve().parents[2]

# Services that run git, docker, PI agents, llama processes or a PTY.
_SPAWNING = {
    "docker-compose.yml": ["factory-worker", "orchestrator", "factory-retention"],
}


@pytest.mark.parametrize("compose_file, service",
                         [(f, s) for f, services in _SPAWNING.items() for s in services])
def test_subprocess_spawning_services_run_an_init(compose_file, service):
    services = yaml.safe_load((_REPO / compose_file).read_text())["services"]
    assert services[service].get("init") is True, f"{compose_file}: {service} has no init"


def test_context_service_runs_its_own_init_because_docker_init_would_expose_its_environment():
    # docker-init is dumpable and holds the container environment, readable from /proc/1/environ by a same-uid
    # stdio MCP child (F-06). The image's own init reaps orphans and is non-dumpable.
    service = yaml.safe_load((_REPO / "docker-compose.yml").read_text())["services"]["context-service"]
    dockerfile = (_REPO / "context-service" / "Dockerfile").read_text()

    assert not service.get("init")
    assert 'ENTRYPOINT ["python", "-m", "src.container_init"]' in dockerfile


def test_each_run_sandbox_runs_an_init(tmp_path):
    os.makedirs(tmp_path / "repo")
    compose = sandbox_docker._write_compose_file(str(tmp_path), "img:latest", {}, run_id="r1")

    sandbox = yaml.safe_load(Path(compose).read_text())["services"]["sandbox"]

    assert sandbox.get("init") is True
