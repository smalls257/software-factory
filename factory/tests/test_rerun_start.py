"""A rerun starts from main, or from the work an earlier run of the task saved, as the person chose."""

from __future__ import annotations

import pytest

from factory.cycle_input import LoopCycleInput
from factory.pipeline_setup import _start_branch
from factory.state import FactoryState
from factory.tests.test_nested_pause import _git, cloned_repo  # noqa: F401
from factory.workspace_prep import SAVED_WORK_NOTE, restore_saved_work


def _rerun(clone, **bound):
    inp = LoopCycleInput(RunId="r", PinId="p", ContentHash="h", CycleNumber=0, Closure={}, Carry={}, BoundParams=bound)
    return _start_branch(inp, FactoryState(task="t", repo="o/r", workspace=str(clone), branch="agent/x"))


def test_saved_work_is_restored_uncommitted_and_the_agents_are_told(cloned_repo):  # noqa: F811
    clone, _ = cloned_repo
    state = _rerun(clone, start_from="saved_work")
    assert (clone / "feature.py").exists()
    # Uncommitted: the commit step fails a run whose working tree has no changes.
    assert _git(clone, "status", "--porcelain") == "?? feature.py"
    assert _git(clone, "rev-parse", "HEAD") == _git(clone, "rev-parse", "origin/main")
    assert state.feedback_reason == SAVED_WORK_NOTE


def test_a_rerun_from_main_leaves_the_saved_work_out(cloned_repo):  # noqa: F811
    clone, _ = cloned_repo
    state = _rerun(clone)
    assert not (clone / "feature.py").exists()
    assert state.feedback_reason is None


def test_no_saved_work_stops_the_rerun_instead_of_starting_over(cloned_repo):  # noqa: F811
    clone, _ = cloned_repo
    with pytest.raises(RuntimeError, match="no saved work to continue"):
        restore_saved_work(str(clone), "agent/never-pushed")
