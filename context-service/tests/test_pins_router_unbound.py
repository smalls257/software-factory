"""POST /pins maps an unbound required slot to 422, not a 500.

Fake repositories return real-shaped rows; the router only delegates, so the
behaviour under test is the exception-to-status mapping.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.pin_resolver import UnboundRequiredSlot, UnresolvedRepeatBudget
from src.routers.pins import router


class _FakeLoopRepo:
    async def get_loop_version(self, name, namespace, version):
        return {
            "id": "11111111-1111-1111-1111-111111111111",
            "name": name,
            "version": version,
            "graph": {},
            "params": [],
        }


class _FailingPinRepo:
    def __init__(self, failure: Exception):
        self._failure = failure

    async def cut_pin(self, loop_version, namespace, params):
        raise self._failure

    async def preview_pin(self, loop_version, namespace, params):
        raise self._failure


class _PreviewOnlyPinRepo:
    def __init__(self):
        self.cut_calls = 0

    async def cut_pin(self, loop_version, namespace, params):
        self.cut_calls += 1
        return {"id": "real-id", "dry_run": False}

    async def preview_pin(self, loop_version, namespace, params):
        return {
            "id": "00000000-0000-0000-0000-000000000000",
            "namespace": namespace,
            "loop": {"name": loop_version["name"], "version": loop_version["version"]},
            "bound_params": params,
            "closure": {"entry_node": "coder", "nodes": [], "edges": []},
            "content_hash": "deadbeef" * 8,
            "created_at": "2026-12-13T00:00:00+00:00",
            "dry_run": True,
        }


def _client_failing_with(failure: Exception) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.state.loop_repo = _FakeLoopRepo()
    app.state.pin_repo = _FailingPinRepo(failure)
    return TestClient(app)


def _cut(client: TestClient):
    return client.post("/pins", json={"loop": "demo@1", "namespace": "local", "params": {}})


def test_cut_pin_with_an_unbound_required_slot_is_422():
    client = _client_failing_with(UnboundRequiredSlot("required slots not bound: ticket"))
    response = _cut(client)
    assert response.status_code == 422
    assert "ticket" in response.json()["detail"]


def test_cut_pin_with_an_unresolved_repeat_budget_is_422():
    client = _client_failing_with(UnresolvedRepeatBudget("max_cycles did not resolve"))
    response = _cut(client)
    assert response.status_code == 422
    assert "max_cycles" in response.json()["detail"]


def test_post_pins_dry_run_delegates_to_preview_pin_without_cutting():
    app = FastAPI()
    app.include_router(router)
    app.state.loop_repo = _FakeLoopRepo()
    pin_repo = _PreviewOnlyPinRepo()
    app.state.pin_repo = pin_repo
    client = TestClient(app)

    response = client.post(
        "/pins?dry_run=true",
        json={"loop": "demo@1", "namespace": "local", "params": {"stack": "python"}},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "00000000-0000-0000-0000-000000000000"
    assert payload["dry_run"] is True
    assert payload["loop"] == {"name": "demo", "version": 1}
    assert payload["bound_params"] == {"stack": "python"}
    assert pin_repo.cut_calls == 0


def test_post_pins_dry_run_maps_closure_failures_to_422():
    client = _client_failing_with(UnboundRequiredSlot("required slots not bound: repo"))
    response = client.post("/pins?dry_run=true", json={"loop": "demo@1", "namespace": "local", "params": {}})
    assert response.status_code == 422
    assert "repo" in response.json()["detail"]
