"""Tests for the escalation node."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from factory.nodes._failed_work_pr import _format_failure_report
from factory.nodes.publish_failed_work import publish_failed_work_node


class TestFormatFailureReport:
    def test_includes_task_id_and_title(self, base_state):
        report = _format_failure_report(base_state)
        assert "#42" in report
        assert base_state["task"] in report

    def test_includes_attempts(self, base_state):
        state = {**base_state, "attempt": 3}
        report = _format_failure_report(state)
        assert "**Attempts used:** 3" in report

    def test_includes_error(self, base_state):
        state = {**base_state, "error": "NullReferenceException on line 42"}
        report = _format_failure_report(state)
        assert "NullReferenceException on line 42" in report


class TestEscalateNode:
    @pytest.fixture(autouse=True)
    def _clone_with_work(self, base_state, tmp_path):
        """A run that reached publish_failed_work with a clone; without one there is nothing to publish."""
        base_state.workspace = str(tmp_path)

    def _mock_git(self, returncode: int = 0):
        proc = MagicMock()
        proc.returncode = returncode
        proc.stderr = ""
        proc.stdout = "1\n"  # one commit ahead of base
        return proc

    def test_opens_draft_pr(self, base_state):
        with (
            patch("factory.nodes.publish_failed_work._run") as mock_run,
            patch("factory.nodes.publish_failed_work.httpx.post") as mock_post,
            patch("factory.nodes.publish_failed_work.get_installation_token", return_value="tok"),
        ):
            mock_run.return_value = self._mock_git(0)
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"html_url": "https://github.com/org/repo/pull/2", "number": 2}
            mock_post.return_value = mock_resp

            result = publish_failed_work_node(base_state)

        assert result.status.value == "failed"
        create_call_json = mock_post.call_args_list[0].kwargs["json"]
        assert create_call_json["draft"] is True

    def test_draft_pr_title_format(self, base_state):
        with (
            patch("factory.nodes.publish_failed_work._run") as mock_run,
            patch("factory.nodes.publish_failed_work.httpx.post") as mock_post,
            patch("factory.nodes.publish_failed_work.get_installation_token", return_value="tok"),
        ):
            mock_run.return_value = self._mock_git(0)
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"html_url": "https://...", "number": 2}
            mock_post.return_value = mock_resp

            publish_failed_work_node(base_state)

        title = mock_post.call_args_list[0].kwargs["json"]["title"]
        assert "[Agent - Failed]" in title

    def test_applies_agent_failed_label(self, base_state):
        with (
            patch("factory.nodes.publish_failed_work._run") as mock_run,
            patch("factory.nodes.publish_failed_work.httpx.post") as mock_post,
            patch("factory.nodes.publish_failed_work.get_installation_token", return_value="tok"),
        ):
            mock_run.return_value = self._mock_git(0)
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"html_url": "https://...", "number": 2}
            mock_post.return_value = mock_resp

            publish_failed_work_node(base_state)

        label_call_json = mock_post.call_args_list[1].kwargs["json"]
        assert "agent-failed" in label_call_json["labels"]

    def test_posts_failure_report_comment(self, base_state):
        with (
            patch("factory.nodes.publish_failed_work._run") as mock_run,
            patch("factory.nodes.publish_failed_work.httpx.post") as mock_post,
            patch("factory.nodes.publish_failed_work.get_installation_token", return_value="tok"),
        ):
            mock_run.return_value = self._mock_git(0)
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"html_url": "https://...", "number": 2}
            mock_post.return_value = mock_resp

            publish_failed_work_node(base_state)

        # post called: create PR, add labels, post comment
        assert mock_post.call_count == 3
        comment_body = mock_post.call_args_list[2].kwargs["json"]["body"]
        assert "Agent Failure Report" in comment_body

    def test_returns_failed_status_even_when_github_api_fails(self, base_state):
        with (
            patch("factory.nodes.publish_failed_work._run") as mock_run,
            patch("factory.nodes.publish_failed_work.httpx.post", side_effect=httpx.ConnectError("network error")),
            patch("factory.nodes.publish_failed_work.get_installation_token", return_value="tok"),
        ):
            mock_run.return_value = self._mock_git(0)
            result = publish_failed_work_node(base_state)

        assert result.status.value == "failed"
