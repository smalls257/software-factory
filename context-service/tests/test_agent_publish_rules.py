"""Publish rules for engine choice (design section 6 item 4): the submit contract and `engines`.

No database: a fake registry returns what the router hands it, so the 422s under test are
the router's own decisions.
"""
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.implementations.agent_definition_repository import Ok
from src.models import AgentDefinition
from src.routers.agent_definitions import _reject_bad_wire_shape, _require_submit_contract, router
from src.starter_kit.agent_publish import publish_agent

from .starter_kit.kit_fixtures import FakeAgentRepo

KIT_AGENTS = Path(__file__).parents[2] / "starter-kit" / "agents"
BODY = {"name": "a", "model_binding": {"model": "m", "provider_id": "p"},
        "prompt": {"system": "s", "task_template": "do {{ task }}"}}


class _Registry:
    async def publish_agent_definition(self, definition):
        return Ok({**definition, "version": 1})


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    app.state.agent_definition_repo = _Registry()
    return TestClient(app)


def _publish(client, **fields):
    return client.post("/agent-definitions", json={**BODY, **fields})


def test_a_submit_tool_with_neither_schema_nor_extension_is_refused(client):
    res = _publish(client, output_contract={"submit_tool": "submit_report"})
    assert res.status_code == 422 and "output_contract.schema" in res.json()["detail"]


def test_a_submit_tool_with_a_schema_publishes(client):
    contract = {"submit_tool": "submit_report", "schema": {"type": "object"}}
    assert _publish(client, output_contract=contract).status_code == 200


def test_a_submit_tool_with_only_a_legacy_extension_still_publishes(client):
    res = _publish(client, output_contract={"submit_tool": "s"}, skills={"pi_extension": "ext/x.ts"})
    assert res.status_code == 200


def test_an_agent_with_no_submit_tool_needs_no_schema(client):
    assert _publish(client, output_contract={"output_file": ".pi-output/x.json"}).status_code == 200


@pytest.mark.parametrize("engines", [["gpt"], ["pi", "gpt"], [], "pi"])
def test_execution_environment_engines_accepts_known_ids_only(client, engines):
    res = _publish(client, execution_environment={"engines": engines})
    assert res.status_code == 422 and "execution_environment.engines" in res.json()["detail"]


@pytest.mark.parametrize("engines", [["pi"], ["cli"], ["pi", "cli"]])
def test_execution_environment_engines_with_known_ids_publishes(client, engines):
    assert _publish(client, execution_environment={"engines": engines}).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("path", sorted(KIT_AGENTS.glob("*.json")), ids=lambda p: p.stem)
async def test_each_real_starter_kit_agent_passes_the_rules_and_publishes_unchanged(path):
    agent = AgentDefinition(**json.loads(path.read_text()))
    _reject_bad_wire_shape(agent)
    _require_submit_contract(agent)
    repo = FakeAgentRepo()
    await publish_agent(repo, agent)
    assert (agent.name, agent.version) in repo.rows


def test_the_four_shipped_kit_agents_are_all_covered():
    assert len(list(KIT_AGENTS.glob("*.json"))) == 4
