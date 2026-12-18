"""Compose must wire webhook secrets in and keep data stores off the LAN.

Guards the Black Box where a secret exists in .env.example but never reaches
the service that checks it, and nothing reports the gap.
"""
import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
LOOPBACK_ONLY_SERVICES = ("postgres", "redis", "context-service", "orchestrator", "langfuse")
WEBHOOK_SECRETS = ("GITHUB_WEBHOOK_SECRET", "JIRA_WEBHOOK_SECRET", "FACTORY_WEBHOOK_SECRET")


@pytest.fixture(scope="module")
def services() -> dict:
    return yaml.safe_load((REPO / "docker-compose.yml").read_text())["services"]


@pytest.mark.parametrize("name", LOOPBACK_ONLY_SERVICES)
def test_data_store_ports_bind_loopback_only(services, name):
    ports = services[name]["ports"]
    assert ports, f"{name} publishes no ports; update this test if that is intended"
    # The orchestrator and Langfuse may take the one documented override (F-02); data stores may not.
    allowed = ("127.0.0.1:",) + (("${FACTORY_UNSAFE_BIND_ADDRESS:-127.0.0.1}:",) if name in ("orchestrator", "langfuse") else ())
    assert all(str(p).startswith(allowed) for p in ports), ports


@pytest.mark.parametrize("secret", WEBHOOK_SECRETS)
def test_orchestrator_receives_webhook_secret(services, secret):
    assert secret in services["orchestrator"]["environment"]


@pytest.mark.parametrize("secret", WEBHOOK_SECRETS)
def test_env_example_documents_webhook_secret(secret):
    lines = (REPO / ".env.example").read_text().splitlines()
    assert any(line.startswith(f"{secret}=") for line in lines)


def test_pi_event_trace_defaults_off(services):
    value = services["factory-worker"]["environment"]
    flat = value if isinstance(value, list) else [f"{k}={v}" for k, v in value.items()]
    assert "FACTORY_PI_EVENT_TRACE=${FACTORY_PI_EVENT_TRACE:-0}" in flat


def test_langfuse_healthcheck_uses_health_route(services):
    cmd = " ".join(services["langfuse"]["healthcheck"]["test"])
    assert "/api/public/health" in cmd and "--spider" in cmd
    # The Langfuse server binds to $HOSTNAME (the container's own address), not
    # loopback, so a localhost probe always fails and the service reads unhealthy.
    assert "localhost" not in cmd and "$$HOSTNAME" in cmd


KNOWN_DEFAULT_PASSWORDS = ("postgres", "clickhouse", "minio", "miniominio")
PASSWORD_KEYS = ("PASSWORD", "SECRET_ACCESS_KEY")


def _environment_pairs(service: dict) -> list[tuple[str, str]]:
    env = service.get("environment", {})
    if isinstance(env, dict):
        return [(k, str(v)) for k, v in env.items()]
    return [tuple(item.split("=", 1)) for item in env if "=" in item]


def test_no_service_environment_carries_a_published_default_password(services):
    offenders = [
        (name, key) for name, service in services.items() for key, value in _environment_pairs(service)
        if any(tag in key for tag in PASSWORD_KEYS) and value.strip("\"") in KNOWN_DEFAULT_PASSWORDS
    ]
    assert not offenders, offenders


def test_no_connection_string_embeds_a_published_default_password(services):
    text = (REPO / "docker-compose.yml").read_text()
    for known in ("postgres:postgres@", "Password=postgres", "password=postgres"):
        assert known not in text, known


@pytest.mark.parametrize("name", ("redis", "langfuse-redis"))
def test_redis_requires_a_password(services, name):
    command = " ".join(services[name]["command"])
    assert "--requirepass" in command
    # The password must come from the container environment, not an argument visible in `ps`.
    assert "$$REDIS_PASSWORD" in command


@pytest.mark.parametrize("name", ("orchestrator", "orchestrator-scheduler"))
def test_the_orchestrator_authenticates_to_redis(services, name):
    redis = dict(_environment_pairs(services[name]))["ConnectionStrings__Redis"]
    assert "password=${REDIS_PASSWORD}" in redis


@pytest.mark.parametrize("secret", WEBHOOK_SECRETS)
def test_compose_refuses_to_start_without_a_webhook_secret(services, secret):
    assert dict(_environment_pairs(services["orchestrator"]))[secret].startswith("${%s:?" % secret)


def test_the_e2e_overlay_publishes_nothing_beyond_loopback():
    # The overlay uses compose's `!override` tag, which yaml.safe_load rejects, so scan the lines.
    overlay = (REPO / "docker-compose.e2e.yml").read_text()
    ports = re.findall(r'^\s+- "([^"]*\d+:\d+)"$', overlay, flags=re.MULTILINE)
    assert ports, "the overlay publishes no ports; this guard would be vacuous"
    assert all(p.startswith("127.0.0.1:") for p in ports), ports


# ── Operator principal and docker API reach (F-02, F-09, F-14) ───────────────

STUDIO_PROXY_IP = "${FACTORY_STUDIO_NGINX_IP:-172.29.77.10}"


def _operator_networks(service: dict) -> list[str]:
    env = service["environment"]
    raw = env.get("Identity__OperatorNetworks") or env.get("FACTORY_OPERATOR_NETWORKS")
    return [part.strip() for part in raw.split(",")]


@pytest.mark.parametrize("name", ("orchestrator", "context-service"))
def test_operator_peers_are_loopback_or_the_studio_proxy_only(services, name):
    # Any container on a private range could otherwise forge Studio's Origin and be the operator.
    allowed = {"127.0.0.0/8", "::1/128", f"{STUDIO_PROXY_IP}/32"}
    assert set(_operator_networks(services[name])) <= allowed


def test_studio_proxy_has_the_fixed_address_the_operator_list_names(services):
    studio = services["frontend"]["networks"]["studio"]
    assert studio["ipv4_address"] == STUDIO_PROXY_IP


def test_only_the_studio_proxy_sits_on_the_studio_network_with_the_services_it_fronts(services):
    members = {n for n, s in services.items() if "studio" in (s.get("networks") or {})}
    assert members == {"frontend", "orchestrator", "context-service"}


def test_docker_proxy_is_reachable_only_from_the_orchestrator(services):
    members = {n for n, s in services.items() if "docker-api" in (s.get("networks") or {})}
    assert members == {"orchestrator", "docker-proxy"}
    assert list(services["docker-proxy"]["networks"]) == ["docker-api"]


def test_docker_api_network_is_internal():
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text())
    assert compose["networks"]["docker-api"]["internal"] is True


def test_orchestrator_allows_the_host_name_helpers_use_to_reach_it(services):
    hosts = services["orchestrator"]["environment"]["AllowedHosts"].split(";")
    assert "host.docker.internal" in hosts


def test_stdio_mcp_allowlist_is_passed_through_and_documented(services):
    # Whole command lines only; unset means stdio discovery is off, which must be discoverable (F-06).
    assert "MCP_STDIO_COMMAND_ALLOWLIST" in services["context-service"]["environment"]
    assert "MCP_STDIO_COMMAND_ALLOWLIST=" in (REPO / ".env.example").read_text()
