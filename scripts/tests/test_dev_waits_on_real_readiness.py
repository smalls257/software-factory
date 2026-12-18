"""`factory dev` prints "Stack up" when every service it waits on is healthy, or merely running when the
service declares no healthcheck. A service that serves HTTP must declare one, or "Stack up" is printed
while it is still migrating (the context service refused the first `factory setup-provider` that way).
"""
from pathlib import Path

import yaml

from factory_sdk.dev import DEFAULT_REQUIRED_SERVICES

REPO = Path(__file__).resolve().parents[2]
# The worker serves nothing: it claims work over outbound HTTP, so "running" is all there is to see.
NO_ENDPOINT = {"factory-worker"}


def test_every_service_factory_dev_waits_on_that_serves_http_declares_a_healthcheck():
    services = yaml.safe_load((REPO / "docker-compose.yml").read_text())["services"]
    missing = sorted(s for s in DEFAULT_REQUIRED_SERVICES - NO_ENDPOINT if "healthcheck" not in services[s])
    assert not missing, f"no healthcheck, so `factory dev` cannot tell when they are ready: {missing}"
