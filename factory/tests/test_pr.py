"""Tests for the PR creation node."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from factory.nodes.open_pull_request import _format_pr_description, _parse_gh_error, open_pull_request_node


def _proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> MagicMock:
    p = MagicMock()
    p.returncode = returncode
    p.stdout = stdout
    p.stderr = stderr
    return p


def _factory_commit_proc() -> MagicMock:
    return _proc(stdout="abc1234 [factory:coder]")


def _empty_proc() -> MagicMock:
    return _proc(stdout="")


class TestFormatPrDescription:
    def _call_with_patched_git(self, state):
        return _format_pr_description(state, files=[], stat="", commits="")

    def test_no_findings_shows_passed(self, base_state):
        desc = self._call_with_patched_git({**base_state, "review_findings": []})
        assert "Passed" in desc
        assert "Findings:** 0" in desc

    def test_with_findings_shows_count(self, base_state):
        desc = self._call_with_patched_git({**base_state, "review_findings": [{"policy_id": "P01"}]})
        assert "1 (see inline comments)" in desc

    def test_includes_github_issue_number(self, base_state):
        desc = self._call_with_patched_git(base_state)
        assert "Closes #42" in desc

    def test_includes_attempt_count(self, base_state):
        desc = self._call_with_patched_git({**base_state, "attempt": 2})
        assert "Attempts:** 2" in desc


class TestPrNode:
    def _make_pr_response(self, url: str = "https://github.com/org/repo/pull/1", number: int = 1) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 201
        resp.json.return_value = {"html_url": url, "number": number, "state": "open"}
        resp.raise_for_status = MagicMock()
        return resp

    def _make_ok_response(self) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status = MagicMock()
        return resp

    def test_happy_path_creates_pr(self, base_state):
        mock_run = _factory_commit_proc()
        mock_httpx = MagicMock()
        mock_httpx.post.side_effect = [
            self._make_pr_response(),
            self._make_ok_response(),  # add labels
            self._make_ok_response(),  # post issue comment
        ]

        with (
            patch("factory.git_client.run_in_sandbox", return_value=mock_run),
            patch("factory.github_client.httpx", mock_httpx),
            patch("factory.nodes.open_pull_request.get_installation_token", return_value="tok"),
        ):
            result = open_pull_request_node(base_state)

        assert result["pr_url"] == "https://github.com/org/repo/pull/1"

    def test_no_factory_commits_returns_error(self, base_state):
        with (
            patch("factory.git_client.run_in_sandbox", return_value=_empty_proc()),
            patch("factory.nodes.open_pull_request.get_installation_token", return_value="tok"),
        ):
            result = open_pull_request_node(base_state)

        assert "no source changes" in result["error"].lower()

    def test_pr_title_format(self, base_state):
        mock_run = _factory_commit_proc()
        mock_httpx = MagicMock()
        mock_httpx.post.side_effect = [
            self._make_pr_response(),
            self._make_ok_response(),
            self._make_ok_response(),
        ]

        with (
            patch("factory.git_client.run_in_sandbox", return_value=mock_run),
            patch("factory.github_client.httpx", mock_httpx),
            patch("factory.nodes.open_pull_request.get_installation_token", return_value="tok"),
        ):
            open_pull_request_node(base_state)

        create_call_kwargs = mock_httpx.post.call_args_list[0].kwargs["json"]
        assert create_call_kwargs["title"].startswith("[Agent] feat:")
        assert create_call_kwargs["draft"] is False


class TestParseGhError:
    def test_extracts_message_from_json_body(self):
        resp = MagicMock()
        resp.json.return_value = {"message": "Validation failed", "errors": []}
        assert _parse_gh_error(resp) == "Validation failed"

    def test_falls_back_to_text_when_body_not_json(self):
        import json as _json
        resp = MagicMock()
        resp.json.side_effect = _json.JSONDecodeError("expecting value", "", 0)
        resp.text = "<html>500 Internal Server Error</html>"
        assert _parse_gh_error(resp).startswith("<html>500")

    def test_falls_back_to_text_when_body_is_not_dict(self):
        resp = MagicMock()
        resp.json.return_value = ["not", "a", "dict"]
        resp.text = "raw response"
        assert _parse_gh_error(resp) == "raw response"
