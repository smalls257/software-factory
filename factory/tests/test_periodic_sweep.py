"""The periodic sweep loop calls sweep_orphaned_sandboxes on every tick.

State-based assertions via a `calls` list — no MagicMock, no assert_called_*.
The fake is installed with monkeypatch.setattr on the module-bound symbol.
"""
from __future__ import annotations

import asyncio

import pytest

from factory import worker_loop


async def _drive_loop(monkeypatch, fake_sweep, interval: float, dwell: float) -> None:
    """Swap in the fake, run the loop for `dwell` seconds, then cancel cleanly."""
    monkeypatch.setattr(worker_loop, "sweep_orphaned_sandboxes", fake_sweep)
    task = asyncio.create_task(worker_loop._orphan_sweep_loop(interval))
    await asyncio.sleep(dwell)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


@pytest.mark.asyncio
async def test_sweep_loop_ticks_on_interval(monkeypatch):
    calls: list[int] = []

    def fake_sweep() -> None:
        calls.append(1)

    await _drive_loop(monkeypatch, fake_sweep, interval=0.01, dwell=0.05)

    assert len(calls) >= 2, f"expected at least 2 ticks, got {len(calls)}"


@pytest.mark.asyncio
async def test_sweep_loop_swallows_exceptions_and_keeps_going(monkeypatch):
    calls: list[int] = []

    def flaky_sweep() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")

    await _drive_loop(monkeypatch, flaky_sweep, interval=0.01, dwell=0.05)

    assert len(calls) >= 2, "loop must survive an exception and continue"
