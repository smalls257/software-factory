from src.models import AgentDefinition
from src.starter_kit.agent_publish import KitItemConflict, publish_agent

from .kit_fixtures import FakeAgentRepo, agent_payload

import pytest

BINDING = {"model": "qwen", "provider_id": "local-llama"}


def _agent(version=1, **overrides) -> AgentDefinition:
    return AgentDefinition(**{**agent_payload("coder", version), **overrides})


async def test_new_agent_is_inserted():
    repo = FakeAgentRepo()
    await publish_agent(repo, _agent())
    assert ("coder", 1) in repo.rows


async def test_upgrade_copies_the_model_binding_from_the_latest_earlier_version():
    repo = FakeAgentRepo()
    repo.rows[("coder", 1)] = {**_agent(1).model_dump(), "model_binding": BINDING}
    await publish_agent(repo, _agent(2))
    assert repo.rows[("coder", 2)]["model_binding"] == BINDING


async def test_same_content_is_left_alone_even_with_an_operator_binding():
    repo = FakeAgentRepo()
    repo.rows[("coder", 1)] = {**_agent(1).model_dump(), "model_binding": BINDING, "id": "db-added"}
    await publish_agent(repo, _agent(1))
    assert repo.upserts == [] and repo.rows[("coder", 1)]["model_binding"] == BINDING


async def test_different_content_at_the_same_version_conflicts_and_is_not_written():
    repo = FakeAgentRepo()
    repo.rows[("coder", 2)] = {**_agent(2).model_dump(), "description": "operator's own"}
    with pytest.raises(KitItemConflict, match="agent coder@2 already exists with different content"):
        await publish_agent(repo, _agent(2))
    assert repo.upserts == [] and repo.rows[("coder", 2)]["description"] == "operator's own"
