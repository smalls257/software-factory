"""A real local git workspace, as the runner sees it when no sandbox container is in play."""

import os
import subprocess
from pathlib import Path

_AUTHOR = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}


def make_git_workspace(tmp_path: Path, monkeypatch, files: dict[str, str] | None = None) -> Path:
    """Committed workspace; isolation is forced to none so git runs as the test user, not an agent user."""
    monkeypatch.setattr("factory.isolation._MODE", "none")  # captured at import, so the env var is too late
    workspace = tmp_path / "ws"
    workspace.mkdir()
    for name, text in (files or {"README.md": "x\n"}).items():
        (workspace / name).parent.mkdir(parents=True, exist_ok=True)
        (workspace / name).write_text(text)
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", *cmd], cwd=workspace, check=True, env={**os.environ, **_AUTHOR})
    return workspace
