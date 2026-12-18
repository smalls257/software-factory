"""Real `gh codespace ssh` flattens a remote exit code to 1; the code a caller branches on must survive."""

from __future__ import annotations

import subprocess

from factory.agent_workspace._codespaces_ssh import with_remote_exit_code


def _gh_result(returncode: int, stderr: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["gh"], returncode=returncode, stdout="", stderr=stderr)


def test_the_remote_code_replaces_the_flattened_one():
    """Run 88e39d13: POLICIES.md's 'absent' exit 3 arrived as 1 and failed the coder before it started."""
    assert with_remote_exit_code(_gh_result(1, "shell closed: exit status 3\n")).returncode == 3


def test_a_genuine_gh_failure_keeps_its_code():
    assert with_remote_exit_code(_gh_result(1, "error connecting to codespace: timeout\n")).returncode == 1


def test_success_is_untouched():
    assert with_remote_exit_code(_gh_result(0, "")).returncode == 0
