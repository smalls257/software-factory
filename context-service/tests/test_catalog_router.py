from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models import CatalogNode, CatalogNodeVersion, NodeType
from src.routers.catalog import router


class MockCatalogRepo:
    def __init__(self, nodes: list[dict] | None = None) -> None:
        self._nodes: dict[str, CatalogNode] = {}
        for n in nodes or []:
            node = CatalogNode(**n)
            self._nodes[node.name] = node

    async def list_all(self, *, node_type=None, tags=None):
        result = list(self._nodes.values())
        if node_type:
            result = [n for n in result if n.node_type.value == node_type]
        return result

    async def get_by_name(self, name):
        return self._nodes.get(name)

    async def list_versions(self, name):
        return []

    async def create(self, node):
        self._nodes[node.name] = node
        return node

    async def update(self, name, updates, change_summary=""):
        node = self._nodes.get(name)
        if not node:
            return None
        data = node.model_dump()
        data.update(updates)
        updated = CatalogNode(**data)
        self._nodes[name] = updated
        return updated

    async def deactivate(self, name):
        if name not in self._nodes:
            return False
        del self._nodes[name]
        return True


def _make_app(repo: MockCatalogRepo) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.state.catalog_repo = repo
    return app


_CODER_DATA = {
    "name": "coder",
    "node_type": NodeType.AGENT,
    "description": "A coder node",
    "reads": ["workspace"],
    "writes": ["error"],
}


def test_list_nodes_returns_all():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.get("/api/catalog/nodes")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    assert data[0]["name"] == "coder"


def test_get_node_returns_node():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.get("/api/catalog/nodes/coder")
    assert res.status_code == 200
    assert res.json()["name"] == "coder"


def test_get_nonexistent_node_returns_404():
    client = TestClient(_make_app(MockCatalogRepo()))
    res = client.get("/api/catalog/nodes/nonexistent")
    assert res.status_code == 404


def test_create_node():
    client = TestClient(_make_app(MockCatalogRepo()))
    res = client.post("/api/catalog/nodes", json={
        "name": "new-node",
        "node_type": "agent",
        "description": "A new node",
    })
    assert res.status_code == 201
    assert res.json()["name"] == "new-node"


def test_create_duplicate_node_returns_409():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.post("/api/catalog/nodes", json={
        "name": "coder",
        "node_type": "agent",
    })
    assert res.status_code == 409


def test_update_node():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.put("/api/catalog/nodes/coder", json={
        "description": "Updated description",
        "change_summary": "Fixed description",
    })
    assert res.status_code == 200
    assert res.json()["description"] == "Updated description"


def test_update_nonexistent_returns_404():
    client = TestClient(_make_app(MockCatalogRepo()))
    res = client.put("/api/catalog/nodes/ghost", json={"description": "x"})
    assert res.status_code == 404


# gate_policy omit-vs-null: migration 038 makes NULL mean "not declared" as
# distinct from any chosen posture. exclude_none in the update builder used
# to collapse "caller sent null" into "caller sent nothing", so a declared
# gate_policy could be set but never unset via the API (tracker #69).

def test_update_omitting_gate_policy_leaves_existing_value_untouched():
    client = TestClient(_make_app(MockCatalogRepo([{**_CODER_DATA, "gate_policy": "fail_open"}])))
    res = client.put("/api/catalog/nodes/coder", json={"description": "new description"})
    assert res.status_code == 200
    assert res.json()["gate_policy"] == "fail_open"


def test_update_null_gate_policy_clears_it():
    client = TestClient(_make_app(MockCatalogRepo([{**_CODER_DATA, "gate_policy": "fail_open"}])))
    res = client.put("/api/catalog/nodes/coder", json={"gate_policy": None})
    assert res.status_code == 200
    assert res.json()["gate_policy"] is None


def test_update_sets_gate_policy_to_valid_value():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.put("/api/catalog/nodes/coder", json={"gate_policy": "route_to_human"})
    assert res.status_code == 200
    assert res.json()["gate_policy"] == "route_to_human"


def test_update_rejects_invalid_gate_policy():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.put("/api/catalog/nodes/coder", json={"gate_policy": "not_a_real_policy"})
    assert res.status_code == 422


def test_update_omit_vs_null_distinction_holds_for_source_code():
    """Proves the fix is general, not a gate_policy special case."""
    client = TestClient(_make_app(MockCatalogRepo([{**_CODER_DATA, "source_code": "print(1)"}])))

    omitted = client.put("/api/catalog/nodes/coder", json={"description": "new description"})
    assert omitted.json()["source_code"] == "print(1)"

    cleared = client.put("/api/catalog/nodes/coder", json={"source_code": None})
    assert cleared.json()["source_code"] is None


def test_delete_node():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.delete("/api/catalog/nodes/coder")
    assert res.status_code == 204


def test_delete_nonexistent_returns_404():
    client = TestClient(_make_app(MockCatalogRepo()))
    res = client.delete("/api/catalog/nodes/ghost")
    assert res.status_code == 404


def test_list_filter_by_type():
    client = TestClient(_make_app(MockCatalogRepo([
        _CODER_DATA,
        {"name": "gate", "node_type": NodeType.EVALUATOR, "reads": [], "writes": []},
    ])))
    res = client.get("/api/catalog/nodes?node_type=agent")
    assert res.status_code == 200
    assert all(n["node_type"] == "agent" for n in res.json())


# --- WP3-G: function_ref must be declared, script nodes are the exception, kind is immutable ---

_DECLARED_REF = "factory.nodes.check_code_quality.check_code_quality_node"


def test_create_with_undeclared_function_ref_is_422():
    client = TestClient(_make_app(MockCatalogRepo()))
    res = client.post("/api/catalog/nodes", json={
        "name": "ghost", "node_type": "action", "function_ref": "factory.nodes.nowhere.ghost",
    })
    assert res.status_code == 422
    assert "factory.nodes.nowhere.ghost" in res.json()["detail"]


def test_create_with_declared_function_ref_succeeds():
    client = TestClient(_make_app(MockCatalogRepo()))
    res = client.post("/api/catalog/nodes", json={
        "name": "quality", "node_type": "evaluator", "function_ref": _DECLARED_REF,
    })
    assert res.status_code == 201


def test_create_script_node_needs_no_function_ref():
    client = TestClient(_make_app(MockCatalogRepo()))
    res = client.post("/api/catalog/nodes", json={
        "name": "calc", "node_type": "action", "runtime": "python", "source_code": "print('{}')",
    })
    assert res.status_code == 201
    assert res.json()["runtime"] == "python"


def test_script_node_cannot_also_name_an_undeclared_function_ref():
    client = TestClient(_make_app(MockCatalogRepo()))
    res = client.post("/api/catalog/nodes", json={
        "name": "calc", "node_type": "action", "runtime": "python", "source_code": "x",
        "function_ref": "factory.nodes.nowhere.ghost",
    })
    assert res.status_code == 422


@pytest.mark.parametrize("extra", [{"runtime": "python"}, {"runtime": "cobol", "source_code": "x"}])
def test_script_node_needs_source_and_a_supported_runtime(extra):
    client = TestClient(_make_app(MockCatalogRepo()))
    res = client.post("/api/catalog/nodes", json={"name": "calc", "node_type": "action", **extra})
    assert res.status_code == 422


def test_update_to_undeclared_function_ref_is_422():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.put("/api/catalog/nodes/coder", json={"function_ref": "factory.nodes.nowhere.ghost"})
    assert res.status_code == 422


def test_update_that_changes_node_kind_is_409():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.put("/api/catalog/nodes/coder", json={"node_type": "action"})
    assert res.status_code == 409


def test_update_restating_the_same_kind_is_accepted():
    client = TestClient(_make_app(MockCatalogRepo([_CODER_DATA])))
    res = client.put("/api/catalog/nodes/coder", json={"node_type": "agent", "description": "x"})
    assert res.status_code == 200
