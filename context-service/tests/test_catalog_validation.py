from __future__ import annotations

import asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models import CatalogNode, FieldType, NodeType, StateFieldDef, ToolDef
from src.routers.catalog import router
from tests.test_catalog_router import MockCatalogRepo
from tests.test_state_field_repository import FakeStateFieldRepository
from tests.test_tool_repository import FakeToolRepository


def _make_app_with_catalogs(
    catalog_nodes=None,
    fields=None,
    tools=None,
):
    app = FastAPI()
    app.include_router(router)
    app.state.catalog_repo = MockCatalogRepo(catalog_nodes or [])

    field_repo = FakeStateFieldRepository()
    for f in fields or []:
        asyncio.run(field_repo.create(f))
    app.state.state_field_repo = field_repo

    tool_repo = FakeToolRepository()
    for t in tools or []:
        asyncio.run(tool_repo.create(t))
    app.state.tool_repo = tool_repo

    return app


def test_create_with_valid_reads_writes():
    app = _make_app_with_catalogs(
        fields=[
            StateFieldDef(name="workspace", field_type=FieldType.STRING),
            StateFieldDef(name="error", field_type=FieldType.STRING),
        ],
    )
    client = TestClient(app)
    res = client.post("/api/catalog/nodes", json={
        "name": "my_node",
        "node_type": "agent",
        "reads": ["workspace"],
        "writes": ["error"],
    })
    assert res.status_code == 201


def test_create_with_unknown_read_returns_422():
    app = _make_app_with_catalogs(fields=[])
    client = TestClient(app)
    res = client.post("/api/catalog/nodes", json={
        "name": "my_node",
        "node_type": "agent",
        "reads": ["nonexistent_field"],
    })
    assert res.status_code == 422
    assert "nonexistent_field" in res.json()["detail"]


def test_update_with_unknown_write_returns_422():
    app = _make_app_with_catalogs(
        catalog_nodes=[{"name": "coder", "node_type": NodeType.AGENT, "reads": [], "writes": []}],
        fields=[StateFieldDef(name="workspace", field_type=FieldType.STRING)],
    )
    client = TestClient(app)
    res = client.put("/api/catalog/nodes/coder", json={
        "writes": ["unknown_field"],
    })
    assert res.status_code == 422
    assert "unknown_field" in res.json()["detail"]
