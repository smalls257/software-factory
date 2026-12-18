"""Changed-file listing for the quality node: one path for local and sandbox
runs, through the same isolation seam as every other worker-side git call.

Under FACTORY_ISOLATION=unix_user the workspace belongs to an agent user, so
plain git run as the worker refuses it ("dubious ownership") -- the listing
must run wrapped by the isolation strategy, with safe.directory set."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap

import pytest

from factory.nodes import quality_listing
from factory.nodes.quality_sandbox import QualityAnalysisUnavailable


def _git(cwd: str, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def _repo_with_one_commit(tmp_path) -> str:
    workspace = str(tmp_path / "repo")
    os.mkdir(workspace)
    _git(workspace, "init", "-q")
    with open(os.path.join(workspace, "a.py"), "w") as f:
        f.write("x = 1\n")
    _git(workspace, "add", "a.py")
    _git(workspace, "commit", "-q", "-m", "first")
    return workspace


class _AgentUserIsolation:
    """Stands in for UnixUserIsolation: wraps each command in a runner that,
    like git on an agent-owned workspace, refuses unless safe.directory names it."""

    def __init__(self, tmp_path, workspace: str) -> None:
        self.log = tmp_path / "wrapped.log"
        self._runner = tmp_path / "as_agent.py"
        self._runner.write_text(textwrap.dedent(f"""
            import os, subprocess, sys
            cmd = sys.argv[1:]
            with open({str(self.log)!r}, "a") as log:
                log.write(" ".join(cmd) + "\\n")
            if cmd[0] == "git" and "safe.directory={workspace}" not in cmd:
                sys.stderr.write("fatal: detected dubious ownership in repository")
                sys.exit(128)
            sys.exit(subprocess.run(cmd).returncode)
        """))

    def wrap_command(self, cmd: list[str]) -> list[str]:
        return [sys.executable, str(self._runner), *cmd]


def test_local_listing_runs_through_the_isolation_seam_with_safe_directory(tmp_path, monkeypatch):
    workspace = _repo_with_one_commit(tmp_path)
    isolation = _AgentUserIsolation(tmp_path, workspace)
    monkeypatch.setattr("factory.isolation.get_isolation", lambda: isolation)

    files = quality_listing.changed_files(workspace, container_id=None)

    assert files == [os.path.join(workspace, "a.py")]
    wrapped = isolation.log.read_text().splitlines()
    assert wrapped and all(f"safe.directory={workspace}" in line for line in wrapped)


def test_a_failed_local_listing_raises_with_gits_reason(tmp_path, monkeypatch):
    not_a_repo = str(tmp_path)
    monkeypatch.setattr("factory.isolation.get_isolation", lambda: _AgentUserIsolation(tmp_path, not_a_repo))

    with pytest.raises(QualityAnalysisUnavailable, match="not a git repository"):
        quality_listing.changed_files(not_a_repo, container_id=None)


def test_sandbox_listing_uses_the_same_path_rooted_at_the_container_workspace(monkeypatch):
    calls: list[tuple[list[str], str, str | None]] = []

    def stub_run(cmd, cwd, container_id=None, timeout=None):
        calls.append((cmd, cwd, container_id))
        return subprocess.CompletedProcess(cmd, 0, "src/app.py\n.github/ci.yml\n", "")

    monkeypatch.setattr(quality_listing, "run_in_sandbox", stub_run)
    root = quality_listing.CONTAINER_WORKSPACE

    assert quality_listing.changed_files("/host/ws", container_id="cid") == [f"{root}/src/app.py"]
    assert calls[0][0][:3] == ["git", "-c", f"safe.directory={root}"]
    assert calls[0][2] == "cid"


def test_an_empty_diff_falls_back_to_tracked_files_and_an_empty_repo_lists_nothing(monkeypatch):
    outputs = iter([subprocess.CompletedProcess([], 0, "", ""), subprocess.CompletedProcess([], 0, "", "")])
    monkeypatch.setattr(quality_listing, "run_in_sandbox", lambda *a, **k: next(outputs))

    assert quality_listing.changed_files("/ws", container_id="cid") == []


def test_a_failed_sandbox_listing_raises(monkeypatch):
    failed = subprocess.CompletedProcess([], 128, "", "fatal: not a git repository")
    monkeypatch.setattr(quality_listing, "run_in_sandbox", lambda *a, **k: failed)

    with pytest.raises(QualityAnalysisUnavailable, match="git exit 128"):
        quality_listing.changed_files("/ws", container_id="cid")


_REAL_RUN = subprocess.run


def _hangs(cmd, **kwargs):
    """A git that never returns: honours a timeout by raising, and fails the
    test outright if called unbounded (which would hang the gate for real).
    Anything else (e.g. the isolation lookup's `id`) runs for real."""
    if "git" not in cmd:
        return _REAL_RUN(cmd, **kwargs)
    if kwargs.get("timeout") is None:
        raise AssertionError(f"unbounded call would hang: {cmd}")
    raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])


def test_a_hung_local_git_times_out_as_a_machinery_failure(tmp_path, monkeypatch):
    workspace = _repo_with_one_commit(tmp_path)
    # Injected at the bounded runner; test_bounded_run.py covers that the real
    # one stops the process group, across sudo too.
    monkeypatch.setattr("factory.nodes._shared.run_bounded",
                        lambda command, **kwargs: _hangs(command, **kwargs))

    with pytest.raises(QualityAnalysisUnavailable, match=rf"timed out after {quality_listing.LISTING_TIMEOUT_S}s"):
        quality_listing.changed_files(workspace, container_id=None)


def test_a_hung_sandbox_git_is_bounded_by_the_same_timeout(monkeypatch):
    timeouts: list[int | None] = []

    def reaped_exec(container_id, cmd, cwd, timeout=None):
        timeouts.append(timeout)
        # The docker backend reaps a timed-out exec and reports exit 124.
        return subprocess.CompletedProcess(cmd, 124, "", "timed out")

    monkeypatch.setattr("factory.agent_workspace.exec_in_sandbox", reaped_exec)

    with pytest.raises(QualityAnalysisUnavailable, match="timed out"):
        quality_listing.changed_files("/ws", container_id="cid")
    assert timeouts and set(timeouts) == {quality_listing.LISTING_TIMEOUT_S}


def test_a_listing_whose_hung_git_cannot_be_stopped_is_a_machinery_failure(tmp_path, monkeypatch):
    """Stopping a timed-out command can itself fail (EPERM across a user
    boundary); that must surface as a machinery failure, not crash the gate."""
    def cannot_stop(*args, **kwargs):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr("factory.nodes._shared.run_bounded", cannot_stop)

    with pytest.raises(QualityAnalysisUnavailable, match="Operation not permitted"):
        quality_listing.changed_files(str(tmp_path), container_id=None)
