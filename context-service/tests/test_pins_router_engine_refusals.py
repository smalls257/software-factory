"""POST /pins answers every engine refusal with 422 and a stable `code` (design 4.2)."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.implementations.pin_engine_snapshot import (
    AgentContractNotNeutral,
    EngineNotSupportedByAgent,
    EngineUnknown,
    ProviderDoesNotServeEngine,
)
from src.routers.pins import router


class _LoopRepo:
    async def get_loop_version(self, name, namespace, version):
        return {"id": "1", "name": name, "version": version, "graph": {}, "params": []}


class _FailingPinRepo:
    def __init__(self, failure):
        self._failure = failure

    async def cut_pin(self, loop_version, namespace, params):
        raise self._failure

    preview_pin = cut_pin


def _post(failure):
    app = FastAPI()
    app.include_router(router)
    app.state.loop_repo = _LoopRepo()
    app.state.pin_repo = _FailingPinRepo(failure)
    return TestClient(app).post("/pins", json={"loop": "build@1", "params": {"engine": "cli"}})


@pytest.mark.parametrize("failure, code, needle", [
    (EngineUnknown("x"), "engine_unknown", "engine 'x' is not one of ['pi', 'cli']"),
    (EngineNotSupportedByAgent("coder", ["pi"], "cli"), "engine_not_supported_by_agent", "agent 'coder'"),
    (ProviderDoesNotServeEngine("local-llama", "cli", "coder"), "provider_does_not_serve_engine",
     "provider 'local-llama' does not serve engine 'cli' (agent 'coder')"),
    (AgentContractNotNeutral("coder@3", "cli"), "agent_contract_not_neutral", "agent 'coder@3'"),
])
def test_each_refusal_is_422_with_its_code_and_a_string_detail(failure, code, needle):
    res = _post(failure)
    assert res.status_code == 422
    assert res.json()["code"] == code
    assert needle in res.json()["detail"]
