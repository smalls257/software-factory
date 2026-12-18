"""score_pull_request_risk's verdict must be observable on its own run_steps row.

The evidence is built from the same values as the routed pr_* keys, so what
is persisted cannot drift from what the graph routed on (Black Box).
"""

from __future__ import annotations

import pytest

from factory.nodes import score_pull_request_risk as mod


@pytest.fixture
def stubbed_context(monkeypatch):
    monkeypatch.setattr(
        mod, "_gather_classify_context", lambda state: (object(), ["a.py"], 7, "", [])
    )
    monkeypatch.setattr(mod, "_check_escalate_triggers", lambda *a: [])
    monkeypatch.setattr(mod, "_check_auto_merge_blockers", lambda *a: [])
    monkeypatch.setattr(mod, "_semantic_escalation_reason", lambda *a: None)
    monkeypatch.setattr(mod, "post_human_review_comment", lambda *a, **k: None)


def _assert_evidence_mirrors_verdict(result, lines_changed):
    assert result["step_evidence"] == {
        "classification": result["pr_classification"],
        "risk_score": result["pr_risk_score"],
        "risk_reasons": result["pr_risk_reasons"],
        "lines_changed": lines_changed,
    }


def test_auto_merge_verdict_is_recorded(stubbed_context):
    result = mod._classify_impl({})

    assert result["pr_classification"] == "auto_merge"
    _assert_evidence_mirrors_verdict(result, 7)
    assert result["lines_changed"] == 7


def test_escalation_verdict_is_recorded(stubbed_context, monkeypatch):
    monkeypatch.setattr(mod, "_check_escalate_triggers", lambda *a: ["risky file"])

    result = mod._classify_impl({})

    assert result["pr_classification"] == "needs_human_review"
    _assert_evidence_mirrors_verdict(result, 7)
    assert result["lines_changed"] == 7
