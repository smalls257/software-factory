"""await_blocking_with_registration renews RunRegistry and kills PI on cancel."""

from __future__ import annotations

from factory.result import Ok
from factory.tests._engine_toolchains import RUN_TOOLCHAINS
import asyncio
import threading

import pytest
from factory.tests._pinned_provider_stubs import LOCAL_PROVIDER, stamp_of

import factory.generic_agent_runner as gar
from factory.agents.backends.pi import PIResult


def _stub_result() -> PIResult:
    return PIResult(text='{"result": "ok"}', tokens=10, status="completed", returncode=0, raw_stderr="")


@pytest.mark.asyncio
async def test_cancellation_kills_the_agent_subprocess(monkeypatch):
    monkeypatch.setattr("factory.nodes._shared.agent_env_overrides", lambda role: Ok({}))

    killed = threading.Event()
    release = threading.Event()
    monkeypatch.setattr(
        "factory.agents.backends.pi.kill_active_process",
        lambda: (killed.set(), release.set()) and None,
    )

    started = threading.Event()

    def blocking_pi(**kwargs):
        started.set()
        release.wait(timeout=5)
        return _stub_result()

    monkeypatch.setattr("factory.agents.backends.pi.run_pi_direct", blocking_pi)

    state = {**RUN_TOOLCHAINS, "workspace": "/tmp/ws"}
    config = {
        "node_name": "coder",
        "task_prompt_template": "write code",
        "model": "M-registry",
        "provider_id": "P-registry",
        "resolved_provider": LOCAL_PROVIDER, "resolved_engine": stamp_of(LOCAL_PROVIDER),
    }

    task = asyncio.ensure_future(gar.run_generic_agent(state, config, run_id="r1"))
    await asyncio.to_thread(started.wait, 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert killed.is_set()
