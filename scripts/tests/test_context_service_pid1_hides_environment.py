"""The context-service container's PID 1 must be the image's own non-dumpable init, not docker-init.

Violation prevented: Infected Core. `init: true` makes docker-init PID 1; it is dumpable and carries the whole
container environment, so a same-uid stdio MCP child reads /proc/1/environ however well the service hides itself (F-06).
"""
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def test_compose_does_not_put_docker_init_in_front_of_the_context_service():
    service = yaml.safe_load((REPO / "docker-compose.yml").read_text())["services"]["context-service"]
    assert not service.get("init"), "init: true makes docker-init PID 1, readable via /proc/1/environ"
    assert "entrypoint" not in service, "an override would bypass the image's own init"


def test_the_image_starts_through_its_own_init():
    dockerfile = (REPO / "context-service" / "Dockerfile").read_text()
    assert 'ENTRYPOINT ["python", "-m", "src.container_init"]' in dockerfile
