"""await_blocking_with_registration renews RunRegistry and kills PI on cancel."""

from __future__ import annotations

import asyncio
import time

import pytest

import factory.generic_agent_runner as gar


@pytest.mark.asyncio
async def test_await_blocking_renews_run_registration(monkeypatch):
    renewals: list[str] = []

    class FakeRegistry:
        def register(self, run_id: str) -> None:
            renewals.append(run_id)

    monkeypatch.setattr(gar, "_run_registry", lambda: FakeRegistry())

    def slow_fn():
        time.sleep(0.03)
        return {"ok": True}

    out = await gar.await_blocking_with_registration(
        slow_fn, run_id="run-123", interval_seconds=0.01,
    )

    assert out == {"ok": True}
    assert renewals.count("run-123") >= 2
