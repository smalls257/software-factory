"""What the Agent Builder serializes is what the pin hydrator reads.

The golden file is written by the frontend serializer test and read here, so the two
packages cannot drift apart again (the old frontend test asserted the shape that crashed
the backend: Paper Tiger).
"""
import json
from pathlib import Path

from src.implementations.pin_registry_hydrator import _node_selectors
from src.models.agent_wire import AgentExecutionEnvironment, AgentSkills

GOLDEN = json.loads((Path(__file__).parents[2] / "scripts/gates/wire/agent_definition_form.golden.json").read_text())


def test_the_golden_skills_are_valid_on_the_write_path():
    AgentSkills.model_validate(GOLDEN["skills"])
    AgentExecutionEnvironment.model_validate(GOLDEN["execution_environment"])


def test_the_hydrator_reads_every_attachment_the_builder_writes():
    selectors = _node_selectors({"skills": GOLDEN["skills"]}, default_all=False)

    assert selectors["skills"][0] == ["pr-security"]
    assert selectors["prompts"][0] == ["ops/triage"]
    assert selectors["mcp_servers"][0] == ["repo-mcp"]
    assert selectors["plugins"][0] == ["aws-ops"]
