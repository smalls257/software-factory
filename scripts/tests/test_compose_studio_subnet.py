"""The studio subnet must be overridable, and the trusted operator address must follow nginx's address.

Violation prevented: Distributed Monolith. Trust and network were hand-copied literals that drifted
apart (or collided with another checkout) silently.
"""
import ipaddress
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((REPO / "docker-compose.yml").read_text())
NGINX_IP = "${FACTORY_STUDIO_NGINX_IP:-172.29.77.10}"


def _service_with_studio_ip() -> dict:
    return next(s for s in COMPOSE["services"].values()
                if isinstance(s.get("networks"), dict) and "studio" in s["networks"])


def test_subnet_is_overridable_with_the_old_default():
    subnet = COMPOSE["networks"]["studio"]["ipam"]["config"][0]["subnet"]
    assert subnet == "${FACTORY_STUDIO_SUBNET:-172.29.77.0/24}"


def test_nginx_address_and_both_operator_trusts_share_one_variable():
    nginx = _service_with_studio_ip()["networks"]["studio"]["ipv4_address"]
    env = COMPOSE["services"]
    trusted = [env["orchestrator"]["environment"]["Identity__OperatorNetworks"],
               env["context-service"]["environment"]["FACTORY_OPERATOR_NETWORKS"]]
    assert nginx == NGINX_IP
    assert all(t.endswith(f",{NGINX_IP}/32") for t in trusted)


def test_defaults_are_consistent_and_documented():
    default_ip = re.search(r":-([\d.]+)\}", NGINX_IP).group(1)
    assert ipaddress.ip_address(default_ip) in ipaddress.ip_network("172.29.77.0/24")
    example = (REPO / ".env.example").read_text()
    assert "FACTORY_STUDIO_SUBNET" in example and "FACTORY_STUDIO_NGINX_IP" in example
