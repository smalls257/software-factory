"""Fail-closed contract for the PR semantic classifier.

A classifier that defaults to "not significant" on LLM failure is the
textbook fail-open anti-pattern: silent failures auto-merge risky PRs. These
tests pin the inverse contract — any classifier failure must escalate to
human review, not silently pass.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from factory.result import Ok

from factory.nodes.score_pull_request_risk import _semantic_escalation_reason
from factory.role_runner import RoleOutputInvalid


@pytest.fixture(autouse=True)
def _no_live_provider_lookup(monkeypatch):
    # The node resolves its role's provider over HTTP; a failed lookup now stops the run.
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))


@pytest.fixture(autouse=True)
def _model_configured(monkeypatch):
    # The classifier refuses to start without a model; these tests are about what happens after.
    monkeypatch.setenv("PI_MODEL", "stub-model")
    monkeypatch.setenv("PI_PROVIDER", "stub-provider")


def _policy(enabled: bool = True):
    from factory.merge_policy import MergePolicy
    p = MergePolicy()
    p.semantic_review.enabled = enabled
    return p


def _state(workspace: str = "/tmp/ws") -> dict:
    return {"workspace": workspace}


def test_semantic_escalation_disabled_skips_llm() -> None:
    """When semantic_review.enabled is False, no LLM call and no escalation."""
    policy = _policy(enabled=False)
    result = _semantic_escalation_reason(policy, "some diff", _state())
    assert result is None


def test_semantic_escalation_empty_diff_skips_llm() -> None:
    """Empty diff means nothing to classify — skip LLM."""
    policy = _policy(enabled=True)
    result = _semantic_escalation_reason(policy, "", _state())
    assert result is None


def test_semantic_escalation_fails_closed_on_role_output_invalid() -> None:
    """RoleOutputInvalid must escalate, not auto-merge."""
    policy = _policy(enabled=True)
    with patch("factory.nodes.score_pull_request_risk.run_role_with_schema") as mock:
        mock.side_effect = RoleOutputInvalid("pull_request_risk_scorer", 2, "bad json")
        result = _semantic_escalation_reason(policy, "diff content", _state())

    assert result is not None
    assert "classifier_error" in result.lower()


def test_semantic_escalation_significant_true_returns_reason() -> None:
    """When LLM says significant=True, reason is returned."""
    from factory.schemas.pull_request_risk_output import PullRequestRiskOutput
    policy = _policy(enabled=True)
    with patch("factory.nodes.score_pull_request_risk.run_role_with_schema") as mock:
        mock.return_value = PullRequestRiskOutput(significant=True, reason="changes auth logic")
        result = _semantic_escalation_reason(policy, "diff content", _state())

    assert result == "changes auth logic"


def test_semantic_escalation_significant_false_returns_none() -> None:
    """When LLM says significant=False, no escalation."""
    from factory.schemas.pull_request_risk_output import PullRequestRiskOutput
    policy = _policy(enabled=True)
    with patch("factory.nodes.score_pull_request_risk.run_role_with_schema") as mock:
        mock.return_value = PullRequestRiskOutput(significant=False, reason="pure refactor")
        result = _semantic_escalation_reason(policy, "diff content", _state())

    assert result is None
