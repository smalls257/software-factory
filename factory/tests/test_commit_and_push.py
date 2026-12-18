"""Tests for the commit_and_push helper and node-level commit wiring."""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest

from factory.result import Ok

from factory.nodes.git_publish import commit_and_push


@pytest.fixture(autouse=True)
def _agent_profile_lookup_stubbed(monkeypatch):
    """The role's provider profile is looked up over HTTP; a test must never reach the live service."""
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({"PI_MODEL": "m-local", "PI_PROVIDER": "compat_chat"}))


def _proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> MagicMock:
    p = MagicMock()
    p.returncode = returncode
    p.stdout = stdout
    p.stderr = stderr
    return p


class TestCommitAndPush:
    def _patch_run(self, side_effects):
        return patch(
            "factory.nodes.git_publish.run_in_sandbox",
            side_effect=side_effects,
        )

    def test_returns_none_when_nothing_staged(self):
        with self._patch_run([
            _proc(stdout=""),   # git add
            _proc(stdout=""),   # git status --porcelain (empty = nothing staged)
        ]):
            result = commit_and_push(
                workspace="/w", branch="agent/x", container_id=None,
                repo="org/repo", token="tok", node_tag="coder",
            )
        assert result is None

    def test_commits_and_returns_sha_when_changes_exist(self):
        with self._patch_run([
            _proc(),                              # git add
            _proc(stdout="M src/File.cs\n"),      # git status --porcelain
            _proc(),                              # git commit
            _proc(stdout="deadbeef1234\n"),       # git rev-parse HEAD
            _proc(),                              # git push
        ]):
            result = commit_and_push(
                workspace="/w", branch="agent/x", container_id=None,
                repo="org/repo", token="tok", node_tag="coder",
            )
        assert result == "deadbeef1234"

    def test_commit_message_uses_node_tag(self):
        calls = []
        with self._patch_run([
            _proc(),
            _proc(stdout="M file.cs"),
            _proc(),
            _proc(stdout="abc"),
            _proc(),
        ]) as mock_run:
            mock_run.side_effect = lambda cmd, *a, **kw: (
                calls.append(cmd) or _proc(stdout="abc" if "rev-parse" in cmd else "M file.cs" if "status" in cmd else "")
            )
            commit_and_push(
                workspace="/w", branch="b", container_id=None,
                repo="r", token="t", node_tag="test_writer",
            )

        commit_call = next(c for c in calls if "commit" in c)
        assert "[factory:test_writer]" in commit_call

    def test_attempt_suffix_added_when_gt_1(self):
        calls = []
        with patch("factory.nodes.git_publish.run_in_sandbox") as mock_run:
            mock_run.side_effect = lambda cmd, *a, **kw: (
                calls.append(cmd) or _proc(
                    stdout="abc" if "rev-parse" in cmd else "M f.cs" if "status" in cmd else ""
                )
            )
            commit_and_push(
                workspace="/w", branch="b", container_id=None,
                repo="r", token="t", node_tag="coder", attempt=3,
            )

        commit_call = next(c for c in calls if "commit" in c)
        assert "attempt 3" in " ".join(commit_call)

    def test_no_attempt_suffix_on_first_attempt(self):
        calls = []
        with patch("factory.nodes.git_publish.run_in_sandbox") as mock_run:
            mock_run.side_effect = lambda cmd, *a, **kw: (
                calls.append(cmd) or _proc(
                    stdout="abc" if "rev-parse" in cmd else "M f.cs" if "status" in cmd else ""
                )
            )
            commit_and_push(
                workspace="/w", branch="b", container_id=None,
                repo="r", token="t", node_tag="coder", attempt=1,
            )

        commit_call = next(c for c in calls if "commit" in c)
        assert "attempt" not in commit_call

    def test_force_pushes_to_origin(self):
        pushed_urls = []
        with patch("factory.nodes.git_publish.run_in_sandbox") as mock_run:
            def _side(cmd, *a, **kw):
                if "push" in cmd:
                    pushed_urls.extend(cmd)
                return _proc(stdout="abc" if "rev-parse" in cmd else "M f.cs" if "status" in cmd else "")
            mock_run.side_effect = _side

            commit_and_push(
                workspace="/w", branch="agent/x", container_id=None,
                repo="org/repo", token="mytoken", node_tag="coder",
            )

        assert "--force" in pushed_urls
        assert any("mytoken@github.com/org/repo.git" in u for u in pushed_urls)


class TestCommitAndPushFailures:
    """A git step that fails must stop the commit, not be reported as a push that happened."""

    def test_a_rejected_push_raises_with_git_s_own_words_and_no_token(self):
        with patch("factory.nodes.git_publish.run_in_sandbox", side_effect=[
            _proc(), _proc(stdout="M a.py\n"), _proc(), _proc(stdout="abc\n"),
            _proc(returncode=1, stderr="error: src refspec agent/x does not match any (https://x-access-token:tok-123@github.com)"),
        ]):
            with pytest.raises(RuntimeError) as raised:
                commit_and_push(
                    workspace="/w", branch="agent/x", container_id=None,
                    repo="org/repo", token="tok-123", node_tag="coder",
                )
        assert "git push failed (exit 1): error: src refspec agent/x does not match any" in str(raised.value)
        assert "tok-123" not in str(raised.value)

    def test_a_failed_commit_stops_before_the_push(self):
        calls = []

        def run(cmd, *a, **kw):
            calls.append(cmd)
            if "commit" in cmd:
                return _proc(returncode=128, stderr="fatal: detected dubious ownership")
            return _proc(stdout="M a.py\n")

        with patch("factory.nodes.git_publish.run_in_sandbox", side_effect=run):
            with pytest.raises(RuntimeError, match="git commit failed"):
                commit_and_push(
                    workspace="/w", branch="agent/x", container_id=None,
                    repo="org/repo", token="t", node_tag="coder",
                )
        assert not any("push" in c for c in calls)
