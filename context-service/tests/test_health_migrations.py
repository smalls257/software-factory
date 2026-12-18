from types import SimpleNamespace

import pytest
from starlette.requests import Request

from src.routers.health import migrations_status


def _request_with_state(**state) -> Request:
    scope = {"type": "http", "app": SimpleNamespace(state=SimpleNamespace(**state))}
    return Request(scope)


@pytest.mark.asyncio
async def test_reports_ledger_head_when_migrations_ran():
    resp = await migrations_status(_request_with_state(migrations_applied=34))
    assert resp == {"status": "applied", "migrations_applied": 34}


@pytest.mark.asyncio
async def test_reports_pending_when_runner_has_not_finished():
    resp = await migrations_status(_request_with_state())
    assert resp["status"] == "pending"
