"""No-op isolation strategy — commands run as the current process user."""

from __future__ import annotations


import os


class NoIsolation:
    """Pass-through: no user switching, no permission changes."""

    def wrap_command(self, cmd: list[str]) -> list[str]:
        return cmd

    def prepare_workspace(self, workspace: str) -> None:
        os.makedirs(workspace, exist_ok=True)

    def cleanup_workspace(self, workspace: str) -> None:
        pass  # the run user owns everything — shutil.rmtree handles it
