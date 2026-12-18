"""End-to-end contract tests for UnixUserIsolation.

These tests exercise the real sudo path against the agent-* OS users that the
worker image bakes in (and that factory/scripts/setup_unix_users.sh creates on
dev hosts). They are the negentropic counterpart to test_isolation_for_role.py:
that file locks the *selection* contract (which strategy you get); this one
locks the *behaviour* contract (the strategy actually switches user).

Tests skip via the `agent_users_available` fixture when the host has not been
set up with agent-* users and the conftest could not create them through
passwordless sudo.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from factory.isolation.unix_user import UnixUserIsolation


pytestmark = pytest.mark.usefixtures("agent_users_available")


def test_wrap_command_produces_sudo_invocation():
    iso = UnixUserIsolation(user="agent-coder")
    wrapped = iso.wrap_command(["echo", "hello"])
    assert wrapped[:5] == ["sudo", "-E", "-u", "agent-coder", "TMPDIR=/tmp"]
    assert wrapped[-3:] == ["--", "echo", "hello"]


def test_wrap_command_runs_as_target_user(tmp_path: Path):
    """Verify the wrapped command actually executes as the target OS user."""
    iso = UnixUserIsolation(user="agent-coder")
    result = subprocess.run(iso.wrap_command(["id", "-un"]), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "agent-coder"


def test_prepare_workspace_creates_dir_owned_by_agent_user():
    # Use /tmp so the agent user can traverse the parent directories — pytest's
    # default tmp_path lives under a 0700 directory the agent cannot enter.
    workspace = Path("/tmp/factory-test-prepare-workspace")
    if workspace.exists():
        subprocess.run(["sudo", "-n", "rm", "-rf", str(workspace)], check=False)

    iso = UnixUserIsolation(user="agent-coder")
    try:
        iso.prepare_workspace(str(workspace))
        assert workspace.exists()
        stat = workspace.stat()
        owner = subprocess.run(
            ["stat", "-f", "%Su", str(workspace)] if os.uname().sysname == "Darwin"
            else ["stat", "-c", "%U", str(workspace)],
            capture_output=True, text=True,
        ).stdout.strip()
        assert owner == "agent-coder", f"workspace owner {owner!r} != agent-coder (mode={oct(stat.st_mode)})"
    finally:
        iso.cleanup_workspace(str(workspace))


def test_cleanup_workspace_removes_agent_owned_files():
    workspace = Path("/tmp/factory-test-cleanup-workspace")
    iso = UnixUserIsolation(user="agent-coder")
    iso.prepare_workspace(str(workspace))
    # Write a file as the agent user to confirm cleanup also drops agent-owned content.
    subprocess.run(
        iso.wrap_command(["bash", "-c", f"echo data > {workspace}/file.txt"]),
        check=True,
    )
    assert (workspace / "file.txt").exists()

    iso.cleanup_workspace(str(workspace))
    assert not workspace.exists()


def test_validate_raises_when_user_missing():
    with pytest.raises(RuntimeError, match="OS user"):
        UnixUserIsolation(user="definitely-not-a-real-user-xyz")
