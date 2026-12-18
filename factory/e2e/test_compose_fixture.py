"""Smoke tests for the docker-compose e2e fixture."""

from __future__ import annotations

import socket

import httpx
import pytest


@pytest.mark.compose
def test_registry_responds(compose_stack):
    resp = httpx.get(f"{compose_stack.registry_url}/v2/", timeout=5)
    # registry:2 may 401 without auth headers; both 200 and 401 prove it's reachable
    assert resp.status_code in (200, 401)


@pytest.mark.compose
def test_sshd_port_open(compose_stack):
    with socket.create_connection(
        (compose_stack.ssh_host, compose_stack.ssh_port), timeout=5,
    ):
        pass
