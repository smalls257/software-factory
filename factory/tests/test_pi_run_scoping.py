"""PH3 — PI backend run-scoping: callback + active-PID must not leak across
concurrent activities. Each Temporal activity is its own asyncio task, so these
tests simulate two concurrent activities and assert no cross-talk."""

from __future__ import annotations

import asyncio

import pytest

import factory.agents.backends._pi_process as _pi_process
import factory.agents.backends.pi as pi


@pytest.mark.asyncio
async def test_output_callback_is_run_scoped_not_shared():
    """Two concurrent activities must each keep their OWN streaming callback.

    Regression: a module-global _output_callback meant whichever run registered
    last hijacked the other run's streaming output (Distributed Monolith).
    """
    seen: dict[str, object] = {}
    proceed = asyncio.Event()

    async def _activity(tag: str):
        cb = lambda event, _t=tag: None
        pi.set_output_callback(cb)
        await proceed.wait()                     # both callbacks now set concurrently
        seen[tag] = pi._current_output_callback()
        assert seen[tag] is cb                   # this run still sees ITS callback

    a = asyncio.create_task(_activity("A"))
    b = asyncio.create_task(_activity("B"))
    await asyncio.sleep(0.01)
    proceed.set()
    await asyncio.gather(a, b)

    assert seen["A"] is not seen["B"]            # no cross-talk between runs


@pytest.mark.asyncio
async def test_active_process_handle_is_run_scoped():
    """kill_active_process must target ONLY the current run's subprocess.

    Regression: a singleton _active_proc_pid meant run A's cancellation killed
    whatever subprocess was launched most recently — usually run B's (cross-kill).
    """
    killed: list[int] = []
    orig_kill = _pi_process._kill_proc_tree
    _pi_process._kill_proc_tree = lambda pid, iso=None: killed.append(pid)
    try:
        proceed = asyncio.Event()

        async def _activity(pid: int):
            pi.install_active_process_handle()
            pi._record_active_process(pid, None)
            await proceed.wait()                 # both pids recorded concurrently
            pi.kill_active_process()

        a = asyncio.create_task(_activity(111))
        b = asyncio.create_task(_activity(222))
        await asyncio.sleep(0.01)
        proceed.set()
        await asyncio.gather(a, b)
    finally:
        _pi_process._kill_proc_tree = orig_kill

    assert sorted(killed) == [111, 222]          # each run killed its OWN pid
