import pytest
from starlette.requests import Request

from src.config import Settings
from src.routers import health


def _request() -> Request:
    return Request({"type": "http"})


def test_stack_role_defaults_to_live(monkeypatch):
    monkeypatch.delenv("FACTORY_STACK_ROLE", raising=False)
    assert Settings(_env_file=None).stack_role == "live"


def test_stack_role_reads_factory_stack_role(monkeypatch):
    monkeypatch.setenv("FACTORY_STACK_ROLE", "e2e")
    assert Settings(_env_file=None).stack_role == "e2e"


@pytest.mark.asyncio
async def test_health_body_reports_the_role(monkeypatch):
    monkeypatch.setattr(health.settings, "stack_role", "e2e")
    body = await health.health(_request())
    assert body == {"status": "ok", "service": "context-service", "stack_role": "e2e"}
