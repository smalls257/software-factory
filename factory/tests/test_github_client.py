from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch
from factory.github_client import GitHubClient


class TestGitHubClient:
    def test_post_issue_comment(self):
        client = GitHubClient(token="test-token")
        mock_resp = MagicMock(status_code=201)
        mock_resp.json.return_value = {"id": 1}
        with patch("factory.github_client.httpx") as mock_httpx:
            mock_httpx.post.return_value = mock_resp
            client.post_issue_comment("org/repo", 42, "Looks good")
            mock_httpx.post.assert_called_once()
            headers = mock_httpx.post.call_args.kwargs["headers"]
            assert "Bearer test-token" in headers["Authorization"]

    def test_create_pr(self):
        client = GitHubClient(token="test-token")
        mock_resp = MagicMock(status_code=201)
        mock_resp.json.return_value = {"html_url": "https://github.com/org/repo/pull/1", "number": 1}
        with patch("factory.github_client.httpx") as mock_httpx:
            mock_httpx.post.return_value = mock_resp
            result = client.create_pr("org/repo", title="feat: add endpoint", head="feature", base="main", body="desc")
            assert result["number"] == 1

    def test_get_pr_files(self):
        client = GitHubClient(token="test-token")
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = [{"filename": "src/main.py", "patch": "@@ -1 +1 @@"}]
        with patch("factory.github_client.httpx") as mock_httpx:
            mock_httpx.get.return_value = mock_resp
            files = client.get_pr_files("org/repo", 1)
            assert files[0]["filename"] == "src/main.py"

    def test_submit_pr_review(self):
        client = GitHubClient(token="test-token")
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"id": 99}
        with patch("factory.github_client.httpx") as mock_httpx:
            mock_httpx.post.return_value = mock_resp
            client.submit_pr_review("org/repo", 1, event="COMMENT", body="LGTM", comments=[])

    def test_merge_pr(self):
        client = GitHubClient(token="test-token")
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"merged": True}
        with patch("factory.github_client.httpx") as mock_httpx:
            mock_httpx.put.return_value = mock_resp
            result = client.merge_pr("org/repo", 1)
            assert result["merged"] is True

    def test_add_labels(self):
        client = GitHubClient(token="test-token")
        mock_resp = MagicMock(status_code=200)
        mock_resp.raise_for_status.return_value = None
        with patch("factory.github_client.httpx") as mock_httpx:
            mock_httpx.post.return_value = mock_resp
            client.add_labels("org/repo", 1, ["auto-merged"])
            mock_httpx.post.assert_called_once()

    def test_update_pr(self):
        client = GitHubClient(token="test-token")
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"number": 1, "body": "updated body"}
        with patch("factory.github_client.httpx") as mock_httpx:
            mock_httpx.patch.return_value = mock_resp
            result = client.update_pr("org/repo", 1, body="updated body")
            assert result["number"] == 1

    def test_get_pr(self):
        client = GitHubClient(token="test-token")
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"number": 1, "state": "open"}
        with patch("factory.github_client.httpx") as mock_httpx:
            mock_httpx.get.return_value = mock_resp
            result = client.get_pr("org/repo", 1)
            assert result["state"] == "open"

    def test_mark_ready_for_review(self):
        client = GitHubClient(token="test-token")
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {
            "data": {"markPullRequestReadyForReview": {"pullRequest": {"id": "abc"}}}
        }
        with patch("factory.github_client.httpx") as mock_httpx:
            mock_httpx.post.return_value = mock_resp
            client.mark_ready_for_review("PR_abc123")
