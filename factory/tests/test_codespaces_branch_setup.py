"""A Codespace starts the run's branch inside itself, as a Docker sandbox does.

The Codespace is created on the default branch (GitHub refuses a branch it does not have, and the
run's branch is not pushed yet). Before this, Codespaces mode skipped branch setup altogether, so the
run committed on main and the push of its branch had nothing to push; a rewind ran `git reset` on the
worker's disk, where a Codespace's clone does not exist.
"""
from __future__ import annotations

import asyncio
import subprocess

import pytest

import factory.agent_workspace as agent_workspace
from factory.cycle_input import LoopCycleInput
from factory.pipeline_setup import _prepare_workspace
from factory.state import FactoryState
from factory.tests.test_nested_pause import _git, cloned_repo  # noqa: F401
from factory.workspace_prep import SAVED_WORK_NOTE, rewind_workspace_if_requested

CODESPACE = "factory-run-r"


@pytest.fixture
def codespace(cloned_repo, monkeypatch):  # noqa: F811
    """exec_in_sandbox reaching a real clone that stands in for the Codespace's /workspace/repo."""
    clone, _ = cloned_repo
    reached = []

    def exec_in_sandbox(container_id, cmd, cwd=None, timeout=None):
        reached.append(container_id)
        return subprocess.run(cmd, cwd=clone, capture_output=True, text=True)

    monkeypatch.setattr(agent_workspace, "exec_in_sandbox", exec_in_sandbox)
    return clone, reached


def _setup(**bound) -> FactoryState:
    inp = LoopCycleInput(RunId="r", PinId="p", ContentHash="h", CycleNumber=0, Closure={}, Carry={}, BoundParams=bound)
    state = FactoryState(task="t", repo="o/r", workspace="/workspace/repo", branch="agent/x", container_id=CODESPACE)
    return asyncio.run(_prepare_workspace(inp, state, observer=False, active_mode="codespaces"))


def test_the_run_branch_is_started_inside_the_codespace(codespace):
    clone, reached = codespace
    _setup()
    assert _git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "agent/x"
    assert reached and set(reached) == {CODESPACE}


def test_saved_work_can_be_continued_in_a_codespace(codespace):
    clone, _ = codespace
    state = _setup(start_from="saved_work")
    assert (clone / "feature.py").exists()
    assert state.feedback_reason == SAVED_WORK_NOTE


def test_a_rewind_resets_the_codespace_clone_not_the_worker_disk(codespace):
    clone, reached = codespace
    first = _git(clone, "rev-list", "--max-parents=0", "HEAD")
    (clone / "scratch.txt").write_text("x")
    _git(clone, "add", "-A")
    _git(clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "later")
    reached.clear()

    rewind_workspace_if_requested(first, "/workspace/repo", container_id=CODESPACE)

    assert _git(clone, "rev-parse", "HEAD") == first
    assert reached == [CODESPACE]
