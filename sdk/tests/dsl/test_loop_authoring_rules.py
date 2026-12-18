"""Rules the loop DSL enforces on every loop it emits, whatever the loop is.

Violation prevented: Silent Fallback at the graph level. dag() once emitted
unconditional edges, so a failed node still flowed to the next step. The
shipped starter loops are checked in starter-kit/tests; this file checks the
authoring tool itself, so it needs no committed loop to exist.
The last class guards the starter-repo templates that people copy.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from factory_sdk.dsl import EXECUTION_MODES, action, agent, loop, phase, phase_gate

REPO_ROOT = Path(__file__).resolve().parents[3]


def _is_failure_condition(condition: object) -> bool:
    if not isinstance(condition, dict):
        return False
    if "op" in condition:
        return condition.get("op") in {"is_not_null", "is_not_empty"} and condition.get("field") == "error"
    if "and" in condition:
        return any(_is_failure_condition(c) for c in condition["and"])
    if "or" in condition:
        return all(_is_failure_condition(c) for c in condition["or"])
    return False


def _is_ungated(condition: object) -> bool:
    return condition is None or (isinstance(condition, dict) and "always" in condition)


def _find_ungated_non_sink_edges(graph: dict) -> list[dict]:
    edges = graph.get("edges") or []
    outbound = lambda n: [e for e in edges if e.get("source") == n]
    clean, frontier = {graph["entry_node"]}, [graph["entry_node"]]
    while frontier:
        for edge in outbound(frontier.pop()):
            target = edge.get("target")
            if not _is_failure_condition(edge.get("condition")) and target not in clean:
                clean.add(target)
                frontier.append(target)
    sinks = {
        n for n in ({e.get("source") for e in edges} - clean)
        if all(e.get("target") == "END" for e in outbound(n)) and not n.startswith("agent:")
    }
    return [e for e in edges if e.get("source") not in sinks and _is_ungated(e.get("condition"))]


class TestExecutionModeDsl:
    def test_observer_execution_mode_emits_field_in_to_dict(self):
        @loop(name="obs", description="Observer loop", execution_mode="observer")
        def obs():
            return loop.dag(action("check_health_url@1"))

        payload = obs.to_dict()
        assert payload["execution_mode"] == "observer"
        assert obs._loop_def.execution_mode == "observer"

    def test_omitted_execution_mode_stays_absent_from_payload(self):
        @loop(name="std", description="Default loop")
        def std():
            return loop.dag(agent("coder@1"))

        payload = std.to_dict()
        assert "execution_mode" not in payload
        assert std._loop_def.execution_mode is None

    def test_unsupported_execution_mode_raises_at_authoring_time(self):
        with pytest.raises(ValueError, match="bogus_mode"):
            @loop(name="bad", description="", execution_mode="bogus_mode")
            def bad():
                return loop.dag(agent("coder@1"))

    def test_execution_mode_works_with_phased_loops(self):
        @loop(name="phased_obs", description="", execution_mode="observer")
        def phased_obs():
            return loop.phases(
                phase("watch", type="observe", lifecycles=["watch_health@1"], gate=phase_gate.always_done()),
            ).outputs("error")

        assert phased_obs.to_dict()["execution_mode"] == "observer"

    def test_dsl_init_exports_execution_modes(self):
        assert {"standard", "sandbox", "observer"} <= EXECUTION_MODES


class TestDagGatesEveryEdge:
    def test_a_dag_chain_leaves_no_edge_unconditional(self):
        @loop(name="chain", description="Three steps in a row")
        def chain():
            return loop.dag(agent("coder@1"), action("commit_and_push@1"), action("open_pull_request@1"))

        edges = chain.to_dict()["graph"]["edges"]
        assert len(edges) == 3
        assert not [e for e in edges if _is_ungated(e.get("condition"))]
        assert edges[-1]["target"] == "END"


class TestShippedTemplates:
    def test_github_actions_aws_oidc_template_contains_oidc_and_gates(self):
        text = (REPO_ROOT / "templates/github-actions/aws-cicd-gated.yml").read_text()
        assert "id-token: write" in text
        assert "workflow_dispatch:" in text
        # Pinned by commit SHA (F-19); the tag survives as a trailing comment.
        assert re.search(r"aws-actions/configure-aws-credentials@[0-9a-f]{40} # v4", text)
        assert "AWS_ACCESS_KEY_ID" not in text
        assert (REPO_ROOT / "templates/github-actions/README.md").is_file()

    def test_starter_repo_artifacts_have_valid_schemas(self):
        base = REPO_ROOT / "templates/starter-repo"
        mcp = json.loads((base / ".mcp.json").read_text())
        assert "aws-ops" in mcp["mcpServers"]
        plugin = json.loads((base / "plugins/aws-ops/plugin.json").read_text())
        assert plugin["name"] == "aws-ops"
        loop_def = json.loads((base / "loops/health_check.json").read_text())
        assert loop_def["execution_mode"] == "observer"
        assert not _find_ungated_non_sink_edges(loop_def["graph"])
        skill_text = (base / "skills/prod-triage/SKILL.md").read_text()
        assert skill_text.startswith("---\n") and "name: prod-triage" in skill_text
        prompt_text = (base / "prompts/aws-incident-triage.md").read_text()
        assert prompt_text.startswith("---\n") and "name: aws-incident-triage" in prompt_text
        assert (base / "README.md").is_file()
