from __future__ import annotations

from unittest.mock import MagicMock, patch

from factory.git_client import changed_files, commit_log, diff_stat, run_git


class TestGitClient:
    def test_run_git_injects_safe_directory(self):
        mock_result = MagicMock(stdout="output\n", returncode=0)
        with patch("factory.git_client.run_in_sandbox", return_value=mock_result) as mock_sandbox:
            run_git(["git", "status"], cwd="/workspace")
            cmd = mock_sandbox.call_args[0][0]
            assert "-c" in cmd
            assert "safe.directory=/workspace" in cmd

    def test_diff_stat(self):
        mock_result = MagicMock(stdout=" 2 files changed, 10 insertions(+)\n", returncode=0)
        with patch("factory.git_client.run_in_sandbox", return_value=mock_result):
            result = diff_stat("/workspace", "main", container_id=None)
            assert "2 files changed" in result

    def test_changed_files(self):
        mock_result = MagicMock(stdout="src/main.py\ntests/test_main.py\n", returncode=0)
        with patch("factory.git_client.run_in_sandbox", return_value=mock_result):
            result = changed_files("/workspace", "main", container_id=None)
            assert result == ["src/main.py", "tests/test_main.py"]

    def test_commit_log(self):
        mock_result = MagicMock(stdout="abc1234 feat: add endpoint\n", returncode=0)
        with patch("factory.git_client.run_in_sandbox", return_value=mock_result):
            result = commit_log("/workspace", "main", container_id=None)
            assert "feat: add endpoint" in result

    def test_changed_files_strips_blank_lines(self):
        mock_result = MagicMock(stdout="src/main.py\n\ntests/test_main.py\n", returncode=0)
        with patch("factory.git_client.run_in_sandbox", return_value=mock_result):
            result = changed_files("/workspace", "main", container_id=None)
            assert "" not in result
            assert len(result) == 2
