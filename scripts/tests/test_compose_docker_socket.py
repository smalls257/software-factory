"""The internet-facing orchestrator must reach Docker only through a filtering proxy.

Guards F-14: a raw /var/run/docker.sock mount is host root for any code running in that
service. The orchestrator only starts, attaches to, lists and removes terminal containers, so it
gets a proxy that refuses exec, build, swarm, secrets and the rest of the API.
"""
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
SOCKET = "/var/run/docker.sock"
# Each needs exec/compose/network/build/prune, which no useful filter can withhold.
RAW_SOCKET_SERVICES = {"factory-worker", "factory-retention", "docker-proxy"}
DENIED_BY_PROXY = ("EXEC", "BUILD", "SWARM", "SECRETS", "SERVICES", "TASKS", "NODES", "PLUGINS",
                   "CONFIGS", "SYSTEM", "AUTH", "COMMIT", "DISTRIBUTION", "SESSION", "VOLUMES", "NETWORKS")


@pytest.fixture(scope="module")
def services() -> dict:
    return yaml.safe_load((REPO / "docker-compose.yml").read_text())["services"]


def _mounts_socket(service: dict) -> bool:
    return any(str(v).startswith(f"{SOCKET}:") for v in service.get("volumes", []))


def test_only_the_named_services_mount_the_raw_socket(services):
    holders = {name for name, svc in services.items() if _mounts_socket(svc)}
    assert holders == RAW_SOCKET_SERVICES


def test_orchestrator_talks_to_docker_through_the_proxy(services):
    env = services["orchestrator"]["environment"]
    assert env["DOCKER_HOST"] == "tcp://docker-proxy:2375"
    assert "docker-proxy" in services["orchestrator"]["depends_on"]


@pytest.mark.parametrize("api", DENIED_BY_PROXY)
def test_proxy_refuses_apis_the_orchestrator_never_needs(services, api):
    assert str(services["docker-proxy"]["environment"].get(api, "0")) == "0"


def test_proxy_allows_container_lifecycle_only(services):
    env = services["docker-proxy"]["environment"]
    assert str(env["CONTAINERS"]) == "1" and str(env["POST"]) == "1"


def test_proxy_publishes_no_ports(services):
    assert "ports" not in services["docker-proxy"]
