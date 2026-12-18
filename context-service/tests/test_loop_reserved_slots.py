"""A Loop may not declare the slots the run's placement owns (design 4.1)."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.pin_resolver import ReservedSlotName, validate_ref_grammar
from src.routers.loops import router

GRAPH = {"phases": []}


@pytest.mark.parametrize("name", ["engine", "sandbox_mode", "keep_sandbox_on_failure"])
@pytest.mark.parametrize("key", ["name", "key"])
def test_a_reserved_slot_name_is_refused_naming_the_slot(name, key):
    with pytest.raises(ReservedSlotName, match=f"'{name}'"):
        validate_ref_grammar(GRAPH, [{key: name, "type": "string"}])


def test_the_check_runs_for_graphs_without_phases_too():
    with pytest.raises(ReservedSlotName):
        validate_ref_grammar({"nodes": ["agent:coder@1"]}, [{"name": "engine"}])


def test_other_slot_names_are_untouched():
    validate_ref_grammar(GRAPH, [{"name": "engine_notes"}, {"name": "task"}, "not-a-dict"])


class _Repo:
    async def publish_loop_version(self, payload):
        validate_ref_grammar(payload.get("graph") or {}, payload.get("params"))
        return {}


def test_publishing_a_loop_with_a_reserved_slot_is_a_422():
    app = FastAPI()
    app.include_router(router)
    app.state.loop_repo = _Repo()
    body = {"name": "l", "graph": GRAPH, "params": [{"name": "engine", "type": "string"}]}
    res = TestClient(app).post("/loops", json=body)
    assert res.status_code == 422 and "'engine'" in res.json()["detail"]
