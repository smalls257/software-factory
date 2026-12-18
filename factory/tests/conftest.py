"""Shared test fixtures."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from factory.state import FactoryState, RunStatus

_TINY_REPO_SRC = Path(__file__).parent / "fixtures" / "tiny_repo"

# Keep integration test PI runs short — the fake model responds instantly so
# 60 seconds is more than enough. Without this, orphaned PI processes (left
# behind when pytest is hard-killed) run for the default 1800 s.
os.environ.setdefault("PI_TIMEOUT_SECONDS", "60")


@pytest.fixture(autouse=True, scope="session")
def _kill_pi_on_exit():
    """Kill any lingering PI subprocesses when the test session ends.

    PI runs with start_new_session=True so it survives parent process kills.
    This fixture ensures cleanup happens even if pytest is interrupted.
    """
    yield
    # Slim images (the worker's) ship without procps; there is nothing to reap where pkill is absent.
    if shutil.which("pkill"):
        subprocess.run(["pkill", "-9", "-x", "pi"], capture_output=True)



@pytest.fixture(scope="session")
def fake_model_server():
    """Start a scripted fake-model HTTP server for the test session.

    Each test should call server.set_responses([...]) before running PI.
    The server is shared across the session (port is stable) and cheap to
    reuse because set_responses resets state between tests.
    """
    from factory.tests.fake_model.server import ScriptedResponseServer
    server = ScriptedResponseServer()
    server.start()
    yield server
    server.stop()


@pytest.fixture
def tiny_repo(tmp_path: Path) -> Path:
    """Copy the fixture tiny_repo into a temp dir and give it a 2-commit git history.

    Two commits means `git diff HEAD~1 HEAD` shows the second commit's changes,
    which is what the reviewer recipe expects.
    """
    dest = tmp_path / "tiny_repo"
    shutil.copytree(_TINY_REPO_SRC, dest)

    _git(dest, ["init"])
    _git(dest, ["config", "user.email", "test@factory.local"])
    _git(dest, ["config", "user.name", "Factory Test"])
    _git(dest, ["add", "."])
    _git(dest, ["commit", "-m", "initial commit"])

    # Second commit: small change so `git diff HEAD~1 HEAD` is non-empty.
    (dest / "src" / "app.py").write_text(
        (dest / "src" / "app.py").read_text() + "\n# marker line\n"
    )
    _git(dest, ["add", "."])
    _git(dest, ["commit", "-m", "add marker line"])

    # Under FACTORY_ISOLATION=unix_user the agent-* OS user — different uid from
    # the test runner — needs to write into the workspace (e.g. .pi/agent
    # output dirs). Production prepares the workspace by mkdir'ing it as the
    # agent user; the test fixture cannot do that without losing the seeded
    # git history, so we open the tree to world-writable instead. Safe because
    # the path lives under per-test tmp_path which is itself ephemeral.
    if os.environ.get("FACTORY_ISOLATION") != "none":
        for root, dirs, files in os.walk(dest):
            os.chmod(root, 0o777)
            for f in files:
                os.chmod(os.path.join(root, f), 0o666)

    return dest


def _git(cwd: Path, args: list[str]) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def base_state() -> FactoryState:
    return FactoryState(
        task="Add GET /api/users/{id}/profile endpoint",
        repo="org/sample-api",
        workspace="/workspace/sample-api",
        branch="agent/42-add-user-profile",
        attempt=1,
        gate_passed=False,
        review_passed=False,
        error=None,
        review_findings=[],
        pr_url=None,
        trace_id=None,
        task_id="42",
        github_issue_number=42,
        status=RunStatus.RUNNING,
        total_duration_ms=0,
    )


@pytest.fixture
def passed_gate_state(base_state) -> FactoryState:
    return base_state.model_copy(update={"gate_passed": True})


@pytest.fixture
def failed_gate_state(base_state) -> FactoryState:
    return base_state.model_copy(update={
        "gate_passed": False,
        "error": "Tests failed:\nExpected 200 got 500",
    })


@pytest.fixture
def passed_review_state(passed_gate_state) -> FactoryState:
    return passed_gate_state.model_copy(update={"review_passed": True, "review_findings": []})


@pytest.fixture
def failed_review_state(passed_gate_state) -> FactoryState:
    return passed_gate_state.model_copy(update={
        "review_passed": False,
        "review_findings": [
            {"policy_id": "P01", "confidence": 0.92, "severity": "High", "description": "Direct DB access in controller"},
        ],
    })
