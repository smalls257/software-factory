"""Unix user-based isolation — runs agent commands as a dedicated OS user.

One-time host setup required (run setup_unix_users.sh):
    sudo useradd -r -s /bin/bash -d /dev/null <agent-user>
    # Add sudoers entry so the worker can switch to the agent user:
    echo "$(whoami) ALL=(<agent-user>) NOPASSWD: ALL" | sudo tee /etc/sudoers.d/factory-<role>

Each role can specify its own unix user via the 'unix_user' field in its
role config (roles/<role>.yaml). This replaces the single global AGENT_USER.
"""

from __future__ import annotations

import logging
import os
import subprocess

logger = logging.getLogger(__name__)

# Fallback user for FACTORY_ISOLATION=unix_user (global mode, no per-role config).
AGENT_USER = os.environ.get("FACTORY_AGENT_USER", "agent-factory")


class UnixUserIsolation:
    """Wraps commands with sudo -u <user> so they run as the designated agent user."""

    def __init__(self, user: str | None = None) -> None:
        self._user = user or AGENT_USER
        self._validate()

    def _validate(self) -> None:
        """Fail fast if the agent user or sudo isn't configured on this host."""
        import shutil
        result = subprocess.run(["id", self._user], capture_output=True)
        if result.returncode != 0:
            raise RuntimeError(
                f"unix_user isolation requires OS user '{self._user}' to exist. "
                "Run: sudo bash factory/scripts/setup_unix_users.sh"
            )
        if shutil.which("sudo") is None:
            raise RuntimeError("unix_user isolation requires sudo on PATH")

    def wrap_command(self, cmd: list[str]) -> list[str]:
        # -E preserves the caller's environment (requires SETENV in sudoers).
        # Override TMPDIR to /tmp — the parent's TMPDIR may be user-scoped.
        return ["sudo", "-E", "-u", self._user, "TMPDIR=/tmp", "--", *cmd]

    def prepare_workspace(self, workspace: str) -> None:
        """Create workspace as the agent user so it owns its working directory."""
        subprocess.run(["sudo", "-u", self._user, "mkdir", "-p", workspace], check=True)
        logger.debug("workspace created as %s: %s", self._user, workspace)

    def cleanup_workspace(self, workspace: str) -> None:
        """Remove agent-owned files so the parent process can rmtree the parent dir."""
        result = subprocess.run(
            ["sudo", "-u", self._user, "rm", "-rf", workspace],
            capture_output=True,
        )
        if result.returncode != 0:
            # Workspace may be owned by the worker user (e.g. from a run that
            # pre-dates unix_user isolation).  shutil.rmtree in destroy_sandbox
            # will clean it up as the current user instead.
            logger.warning(
                "sudo rm failed for %s (exit %d) — will fall back to rmtree",
                workspace, result.returncode,
            )
        else:
            logger.debug("workspace removed by %s: %s", self._user, workspace)
