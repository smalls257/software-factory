"""Stores with no authentication must not be published on the host at all.

A helper container is steered by untrusted input. On Docker Desktop every container resolves
host.docker.internal, so any port the host publishes, even on loopback, is reachable from it.
Qdrant and FalkorDB hold the vector and graph memory that feeds every later agent and have no
password, so the only safe publish is none.
"""
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
UNAUTHENTICATED_STORES = ("qdrant", "falkordb")


@pytest.fixture(scope="module")
def services() -> dict:
    return yaml.safe_load((REPO / "docker-compose.yml").read_text())["services"]


@pytest.mark.parametrize("name", UNAUTHENTICATED_STORES)
def test_store_without_auth_publishes_no_host_port(services, name):
    assert not services[name].get("ports"), services[name].get("ports")


@pytest.mark.parametrize("name", UNAUTHENTICATED_STORES)
def test_store_without_auth_is_not_on_the_helper_network(services, name):
    networks = services[name].get("networks") or []
    assert "factory-helpers" not in networks
