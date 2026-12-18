"""Bound to the SAME golden the C# PinCompiler is asserted against.

Violation prevented: two sources of truth for one wire shape. The compiled
path maps closure->node_config in C#; this maps it in Python. Checking both
against one golden is what makes a divergence a red test rather than a live
run that routes fine and configures the agent wrong.
"""
import json
from pathlib import Path

import pytest

from factory.engines.selection import pinned_engine_stamp
from factory.composition.node_config import node_config_from_closure

REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN = REPO_ROOT / "scripts" / "gates" / "wire" / "agent_node_config.golden.json"


@pytest.fixture
def golden() -> dict:
    assert GOLDEN.is_file(), f"missing {GOLDEN} — produced by PinCompiler.SerializeNodeConfigForGolden"
    return json.loads(GOLDEN.read_text())


def test_agent_node_maps_to_the_golden_shape(golden):
    """The closure node whose compilation produced the golden, mapped in Python,
    must produce the same node_config the C# compiler produces."""
    closure_node = {
        "id": "coder",
        "kind": "agent",
        "name": "coder",
        "version": 1,
        "config": {
            "prompt": {"system": golden["system_prompt"], "task_template": golden["task_prompt_template"]},
            "model_binding": {"model": golden["model"], "provider_id": golden["provider_id"]},
            "output_contract": golden["output_contract"],
            "execution_environment": golden["execution_environment"],
            "skills": golden["skills"],
            "params": golden["params"],
        },
    }

    mapped = node_config_from_closure(closure_node)

    for key in ("system_prompt", "task_prompt_template", "model", "provider_id",
                "output_contract", "execution_environment", "skills", "params"):
        assert mapped[key] == golden[key], f"{key} diverges from the C# compiler's golden"


def test_agent_node_carries_no_function_ref(golden):
    """A null function_ref is what routes execute_node to the generic agent path.
    A non-null one would silently send an agent down the catalog dispatch."""
    mapped = node_config_from_closure({
        "id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {},
    })
    assert mapped["function_ref"] is None
    assert mapped["node_type"] == "agent"


def test_action_node_reads_function_ref_and_defaults():
    mapped = node_config_from_closure({
        "id": "pr", "kind": "action", "name": "pr", "version": 59,
        "config": {
            "function_ref": "factory.nodes.open_pull_request:run",
            "defaults": {"model": "qwen/qwen3.6-35b-a3b"},
            "gate_policy": "fail_closed",
        },
    })
    assert mapped["function_ref"] == "factory.nodes.open_pull_request:run"
    assert mapped["model"] == "qwen/qwen3.6-35b-a3b"
    assert mapped["gate_policy"] == "fail_closed"


def test_action_node_tool_entry_gets_the_c_sharp_defaults_when_sparse():
    """PinCompiler.BuildToolConfig (PinCompiler.cs:232-239) defaults a stored
    tool entry's missing fields -- tool_type "mcp", description "", permissions
    {}, name "". A verbatim passthrough of config["tools"] produces a different
    shape than the compiled path for the same sparse input, which is exactly
    the drift this module exists to catch."""
    mapped = node_config_from_closure({
        "id": "reviewer", "kind": "action", "name": "reviewer", "version": 1,
        "config": {"tools": [{"name": "grep"}]},
    })
    assert mapped["tools"] == [{
        "name": "grep",
        "tool_type": "mcp",
        "description": "",
        "permissions": {},
        "schema": None,
    }]


def test_action_node_declares_absence_explicitly_not_by_omission():
    """catalog_nodes carries no output_contract column. Explicit None, matching
    how the C# compiler reports 'not declared' -- an omitted key and a null key
    are different facts to every reader downstream."""
    mapped = node_config_from_closure({
        "id": "commit", "kind": "action", "name": "commit", "version": 1, "config": {},
    })
    assert "output_contract" in mapped
    assert mapped["output_contract"] is None


def test_agent_node_carries_the_pin_stamp_the_engine_is_chosen_from():
    stamp = {"name": "cli"}

    mapped = node_config_from_closure({
        "id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {"resolved_engine": stamp},
    })

    assert pinned_engine_stamp(mapped) == stamp
