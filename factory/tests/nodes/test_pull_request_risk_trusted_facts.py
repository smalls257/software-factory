"""F-05: the merge decision is made from GitHub's view of the pull request, never the agent's checkout.

The agent writes the branch that is being scored. A policy file, file list or diff read from its
sandbox lets it enable auto-merge for its own pull request, so none of them may come from there.
"""

from __future__ import annotations

import pytest

from factory.nodes import score_pull_request_risk as node
from factory.nodes.pull_request_trusted_facts import ChangedFiles, PullRequestFactsUnavailable

PERMISSIVE = "auto_merge:\n  enabled: true\n  max_files_changed: 99\n  max_lines_changed: 9999\nsemantic_review:\n  enabled: false\n"


class StubFacts:
    def __init__(self, policy: str | None, paths: list[str], lines: int = 5):
        self._policy, self._changed = policy, ChangedFiles(paths, lines)
        self.head = "0123abc"

    def head_sha(self):
        return self.head

    def base_policy_text(self):
        return self._policy

    def changed_files(self):
        return self._changed

    def full_diff(self, max_chars):
        return ""


@pytest.fixture(autouse=True)
def _no_pr_comment(monkeypatch):
    monkeypatch.setattr(node, "post_human_review_comment", lambda *a, **k: None)


def _score(monkeypatch, facts, workspace="/nonexistent"):
    monkeypatch.setattr(node, "_facts_source", lambda state: facts)
    return node.score_pull_request_risk_node({"workspace": workspace, "container_id": "sandbox-1"})


def test_a_policy_the_agent_wrote_into_its_branch_does_not_enable_auto_merge(tmp_path, monkeypatch):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "merge-policy.yaml").write_text(PERMISSIVE)

    result = _score(monkeypatch, StubFacts(policy=None, paths=["src/app.py"]), workspace=str(tmp_path))

    assert result["pr_classification"] == "needs_human_review"
    assert "Auto-merge is disabled in policy" in result["pr_risk_reasons"]


def test_the_base_branch_policy_is_what_enables_auto_merge(monkeypatch):
    result = _score(monkeypatch, StubFacts(policy=PERMISSIVE, paths=["src/app.py"]))

    assert result["pr_classification"] == "auto_merge"


@pytest.mark.parametrize("path", [".factory/merge-policy.yaml", ".github/workflows/release.yml"])
def test_editing_the_policy_or_ci_always_reaches_a_person_even_when_the_base_permits_auto_merge(monkeypatch, path):
    result = _score(monkeypatch, StubFacts(policy=PERMISSIVE, paths=["src/app.py", path]))

    assert result["pr_classification"] == "needs_human_review"
    assert any(path in reason for reason in result["pr_risk_reasons"])


def test_a_renamed_away_protected_file_still_counts_as_touched(monkeypatch):
    source = StubFacts(policy=PERMISSIVE, paths=["docs/merge-policy.yaml", ".factory/merge-policy.yaml"])

    assert _score(monkeypatch, source)["pr_classification"] == "needs_human_review"


def test_a_pull_request_github_will_not_describe_routes_to_a_human_instead_of_using_defaults(monkeypatch):
    def unreachable(state):
        raise PullRequestFactsUnavailable("GitHub answered 502")

    monkeypatch.setattr(node, "_facts_source", unreachable)
    result = node.score_pull_request_risk_node({"workspace": "/w"})

    assert result["pr_classification"] == "needs_human_review"
    assert any("502" in reason for reason in result["pr_risk_reasons"])
    assert "error" not in result


def test_a_run_without_a_pull_request_cannot_be_scored_from_the_sandbox():
    with pytest.raises(PullRequestFactsUnavailable):
        node._facts_source({"workspace": "/w", "container_id": "c"})


def test_an_invalid_base_policy_routes_to_a_human(monkeypatch):
    result = _score(monkeypatch, StubFacts(policy="semantic_review:\n  escalation_hints: null\n", paths=["a.py"]))

    assert result["pr_classification"] == "needs_human_review"
    assert any("Invalid merge policy" in reason for reason in result["pr_risk_reasons"])
    assert "error" not in result


def test_the_verdict_records_the_head_sha_that_was_scored(monkeypatch):
    facts = StubFacts(policy=PERMISSIVE, paths=["src/app.py"])
    facts.head = "feedbeef"

    result = _score(monkeypatch, facts)

    assert result["pr_scored_head_sha"] == "feedbeef"


def test_an_unreadable_head_sha_sends_the_pull_request_to_a_person(monkeypatch):
    class NoHead(StubFacts):
        def head_sha(self):
            raise PullRequestFactsUnavailable("GitHub answered 502")

    result = _score(monkeypatch, NoHead(policy=PERMISSIVE, paths=["src/app.py"]))

    assert result["pr_classification"] == "needs_human_review"
