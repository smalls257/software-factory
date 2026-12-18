"""A git command that hangs must be stopped and reported, not left writing to the cached checkout."""
import os

import pytest

from src import git_sync


async def test_a_hung_git_is_stopped_and_reported(monkeypatch, tmp_path):
    pid_file = tmp_path / "pid"
    fake_git = tmp_path / "git"
    fake_git.write_text(f"#!/bin/sh\necho $$ > {pid_file}\nexec sleep 60\n")
    fake_git.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(git_sync, "GIT_TIMEOUT_SECONDS", 1.0)

    with pytest.raises(git_sync.GitSyncError, match="timed out after 1s") as caught:
        await git_sync._run_git(["fetch", "origin"], env=dict(os.environ))

    assert caught.value.status_code == 504
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
