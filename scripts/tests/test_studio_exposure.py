"""Studio must not be an open admin door: loopback publish, and a proxy that holds no key.

Guards the Paper Tiger where every route is "authenticated" because nginx attaches the service keys
for whoever reaches the port (F-02).
"""
import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
UNSAFE_OVERRIDE = "${FACTORY_UNSAFE_BIND_ADDRESS:-127.0.0.1}"


@pytest.fixture(scope="module")
def services() -> dict:
    return yaml.safe_load((REPO / "docker-compose.yml").read_text())["services"]


def _published(services: dict) -> list[tuple[str, str]]:
    return [(name, str(port)) for name, svc in services.items() for port in svc.get("ports", [])]


def test_every_published_port_binds_loopback_unless_the_unsafe_override_is_named(services):
    exposed = [
        (name, port) for name, port in _published(services)
        if not (port.startswith("127.0.0.1:") or port.startswith(UNSAFE_OVERRIDE + ":"))
    ]
    assert exposed == []


@pytest.mark.parametrize("service", ["frontend", "orchestrator"])
def test_operator_facing_ports_use_the_named_unsafe_override(services, service):
    assert all(p.startswith(UNSAFE_OVERRIDE + ":") for p in services[service]["ports"])


def test_frontend_container_receives_no_api_key(services):
    env = services["frontend"]["environment"]
    assert not [k for k in env if k.endswith("API_KEY")]


def test_nginx_template_injects_no_key():
    template = (REPO / "frontend/nginx.conf.template").read_text()
    assert "ORCHESTRATOR_API_KEY" not in template and "CONTEXT_SERVICE_API_KEY" not in template
    assert not re.search(r'X-Api-Key\s+"[^"]', template)
    assert "api_key" not in template


def test_nginx_template_drops_unknown_hosts_with_a_default_server():
    template = (REPO / "frontend/nginx.conf.template").read_text()
    assert re.search(r"listen 3000 default_server;\s+server_name _;\s+return 444;", template)
    assert "server_name localhost 127.0.0.1 [::1]" in template


def test_dev_proxy_injects_no_key():
    config = (REPO / "frontend/vite.config.ts").read_text()
    assert "X-Api-Key" not in config and "api_key" not in config
