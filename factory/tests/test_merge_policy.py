"""Merge policy parser — visible failures, no silent fallback to defaults."""

from __future__ import annotations

import pytest

from factory.merge_policy import (
    InvalidMergePolicyError,
    MergePolicy,
    matches_any,
    parse_merge_policy,
)

SOURCE = ".factory/merge-policy.yaml"


def _parse(body: str | None, override: dict | None = None) -> MergePolicy:
    return parse_merge_policy(body, SOURCE, override)


def test_parse_returns_defaults_when_no_file():
    policy = _parse(None)
    assert isinstance(policy, MergePolicy)
    assert policy.auto_merge.enabled is False


def test_parse_accepts_empty_escalation_hints():
    assert _parse("semantic_review:\n  escalation_hints: []\n").semantic_review.escalation_hints == []


def test_parse_accepts_omitted_escalation_hints():
    assert _parse("semantic_review:\n  enabled: true\n").semantic_review.escalation_hints == []


def test_parse_raises_on_none_for_list_field():
    # Regression: scenario #11 hit human_gate because Pydantic silently
    # accepted None here and the loader fell back to defaults with
    # auto_merge disabled. Loud failure now.
    with pytest.raises(InvalidMergePolicyError):
        _parse("semantic_review:\n  escalation_hints: null\n")


def test_parse_raises_on_unparseable_yaml():
    with pytest.raises(InvalidMergePolicyError):
        _parse("auto_merge: [unclosed\n")


def test_parse_raises_on_type_mismatch():
    with pytest.raises(InvalidMergePolicyError):
        _parse("auto_merge:\n  enabled: not_a_bool\n")


# F-05: the policy and the CI workflows are the two things an agent could edit to approve itself.
PROTECTED_PATHS = [
    ".factory/merge-policy.yaml",
    "sub/.factory/merge-policy.yaml",
    ".github/workflows/ci.yml",
    "svc/.github/workflows/ci.yml",
]


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_protected_paths_always_escalate_by_default(path):
    assert matches_any(path, _parse(None).escalate.always_escalate_patterns)


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_a_policy_cannot_remove_protected_paths_from_escalation(path):
    permissive = "escalate:\n  always_escalate_patterns: []\n"
    assert matches_any(path, _parse(permissive).escalate.always_escalate_patterns)


@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_an_orchestrator_override_cannot_remove_protected_paths_either(path):
    override = {"escalate": {"always_escalate_patterns": ["**/Dockerfile"]}}
    assert matches_any(path, _parse(None, override).escalate.always_escalate_patterns)
