"""score_pull_request_risk routes invalid merge policy to human review without sticky error.

A malformed .factory/merge-policy.yaml is a legitimate "route to human review"
path, not a node failure. Surfacing it via state.error would make the run
terminal-Failed even after the human approves and the PR merges (Leaky
Narrative: error conflates "this node hit a problem" with "the whole run
failed"). The reason lives in pr_risk_reasons + logs; the graph routes via
pr_classification.
"""

from __future__ import annotations

import pytest

from factory.nodes import score_pull_request_risk as node
from factory.nodes.pull_request_trusted_facts import ChangedFiles
from factory.nodes.score_pull_request_risk import score_pull_request_risk_node

INVALID = "semantic_review:\n  escalation_hints: null\n"


class _BasePolicy:
    def head_sha(self):
        return "0123abc"

    def base_policy_text(self):
        return INVALID

    def changed_files(self):
        return ChangedFiles(["a.py"], 1)

    def full_diff(self, max_chars):
        return ""


@pytest.fixture(autouse=True)
def _policy_on_the_base_branch(monkeypatch):
    monkeypatch.setattr(node, "_facts_source", lambda state: _BasePolicy())
    monkeypatch.setattr(node, "post_human_review_comment", lambda *a, **k: None)


def test_risk_scoring_routes_invalid_policy_to_human_review(tmp_path):
    state = {"workspace": str(tmp_path), "container_id": None}
    result = score_pull_request_risk_node(state)

    assert result["pr_classification"] == "needs_human_review"
    assert result["pr_risk_score"] == 1.0
    assert any("Invalid merge policy" in r for r in result["pr_risk_reasons"])
    # Critical: no sticky error — run can complete cleanly after human approves.
    assert "error" not in result


def test_invalid_policy_verdict_is_recorded_as_step_evidence(tmp_path):
    result = score_pull_request_risk_node({"workspace": str(tmp_path), "container_id": None})

    assert result["step_evidence"] == {
        "classification": result["pr_classification"],
        "risk_score": result["pr_risk_score"],
        "risk_reasons": result["pr_risk_reasons"],
        "lines_changed": None,
    }
    assert "lines_changed" not in result
