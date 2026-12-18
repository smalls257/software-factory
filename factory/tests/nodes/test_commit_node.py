"""Fail-loud contract for the commit node.

Extracted out of coder.py's fused thinking+committing shape, this node must
not carry forward coder.py's swallow: coder.py:80-82 catches every
commit/push exception, warns, and continues with sha=None — a Silent
Fallback that surfaced downstream at pr.py with a misleading "no source
changes" message and no trace of the real cause. These tests pin the
opposite contract: both "nothing to commit" and a commit/push failure must
set state["error"] with the real condition named, not a quiet sha=None.
"""

from __future__ import annotations

from unittest.mock import patch

from factory.nodes.commit_and_push import commit_and_push_node
from factory.result import Ok


class TestCommitNodeNoChanges:
    def test_no_changes_sets_loud_error(self, base_state) -> None:
        """Demonstration A: no source changes must be a loud error, not a quiet pass."""
        with (
            patch("factory.nodes.commit_and_push.get_installation_token", return_value="tok"),
            patch("factory.nodes.commit_and_push.commit_and_push", return_value=None),
            patch("factory.nodes.commit_and_push.count_commits_ahead", return_value=Ok(0)),
        ):
            result = commit_and_push_node(base_state)

        assert result.get("error") is not None
        assert "nothing to commit" in result["error"].lower()
        assert result.get("last_commit_sha") is None


class TestCommitNodeSuccess:
    def test_success_sets_sha_and_clears_error(self, base_state) -> None:
        with (
            patch("factory.nodes.commit_and_push.get_installation_token", return_value="tok"),
            patch("factory.nodes.commit_and_push.commit_and_push", return_value="deadbeef"),
        ):
            result = commit_and_push_node(base_state)

        assert result.get("error") is None
        assert result.get("last_commit_sha") == "deadbeef"


class TestCommitNodeGitFailure:
    def test_commit_push_failure_propagates_as_error(self, base_state) -> None:
        """Demonstration B: a commit/push failure must set state["error"], not swallow it."""
        with (
            patch("factory.nodes.commit_and_push.get_installation_token", return_value="tok"),
            patch("factory.nodes.commit_and_push.commit_and_push", side_effect=RuntimeError("push rejected")),
        ):
            result = commit_and_push_node(base_state)

        assert result.get("error") is not None
        assert "push rejected" in result["error"]
        assert result.get("last_commit_sha") is None


class TestCommitNodeAuthFailure:
    def test_token_failure_sets_loud_error(self, base_state) -> None:
        with patch(
            "factory.nodes.commit_and_push.get_installation_token",
            side_effect=RuntimeError("auth failed"),
        ):
            result = commit_and_push_node(base_state)

        assert result.get("error") is not None
        assert "auth failed" in result["error"]
