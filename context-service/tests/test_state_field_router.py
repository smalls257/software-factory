from __future__ import annotations

import asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models import FieldType, StateFieldDef
from src.routers.state_fields import router
from tests.test_state_field_repository import FakeStateFieldRepository


def _make_app(repo=None):
    app = FastAPI()
    app.include_router(router)
    app.state.state_field_repo = repo or FakeStateFieldRepository()
    app.state.catalog_repo = None
    return app


def test_list_empty():
    client = TestClient(_make_app())
    res = client.get("/api/state-fields")
    assert res.status_code == 200
    assert res.json() == []


def test_create_field():
    client = TestClient(_make_app())
    res = client.post("/api/state-fields", json={
        "name": "gate_passed",
        "field_type": "boolean",
        "description": "Whether gate checks passed",
    })
    assert res.status_code == 201
    data = res.json()
    assert data["name"] == "gate_passed"
    assert data["field_type"] == "boolean"


def test_create_duplicate_returns_409():
    repo = FakeStateFieldRepository()
    asyncio.run(
        repo.create(StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN))
    )
    client = TestClient(_make_app(repo))
    res = client.post("/api/state-fields", json={
        "name": "gate_passed",
        "field_type": "boolean",
    })
    assert res.status_code == 409


def test_get_field():
    repo = FakeStateFieldRepository()
    asyncio.run(
        repo.create(StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN))
    )
    client = TestClient(_make_app(repo))
    res = client.get("/api/state-fields/gate_passed")
    assert res.status_code == 200
    assert res.json()["name"] == "gate_passed"


def test_get_nonexistent_returns_404():
    client = TestClient(_make_app())
    res = client.get("/api/state-fields/ghost")
    assert res.status_code == 404


def test_update_field():
    repo = FakeStateFieldRepository()
    asyncio.run(
        repo.create(StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN))
    )
    client = TestClient(_make_app(repo))
    res = client.put("/api/state-fields/gate_passed", json={"description": "Updated"})
    assert res.status_code == 200
    assert res.json()["description"] == "Updated"


def test_delete_field():
    repo = FakeStateFieldRepository()
    asyncio.run(
        repo.create(StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN))
    )
    client = TestClient(_make_app(repo))
    res = client.delete("/api/state-fields/gate_passed")
    assert res.status_code == 204


# ── default_value omit-vs-null: the column is nullable (014_state_fields.sql,
# no NOT NULL) — a field declared with a default should be clearable back to
# "no default". exclude_none in the update builder collapsed "caller sent
# null" into "caller sent nothing", so a declared default_value could be set
# but never cleared via the API (tracker #72).

def test_update_omitting_default_value_leaves_existing_value_untouched():
    repo = FakeStateFieldRepository()
    asyncio.run(
        repo.create(StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN, default_value=True))
    )
    client = TestClient(_make_app(repo))
    res = client.put("/api/state-fields/gate_passed", json={"description": "new description"})
    assert res.status_code == 200
    assert res.json()["default_value"] is True


def test_update_null_default_value_clears_it():
    repo = FakeStateFieldRepository()
    asyncio.run(
        repo.create(StateFieldDef(name="gate_passed", field_type=FieldType.BOOLEAN, default_value=True))
    )
    client = TestClient(_make_app(repo))
    res = client.put("/api/state-fields/gate_passed", json={"default_value": None})
    assert res.status_code == 200
    assert res.json()["default_value"] is None
