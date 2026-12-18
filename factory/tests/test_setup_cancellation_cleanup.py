"""A lease lost mid-setup cancels setup; whatever setup already created must be torn down.

create_sandbox runs in a worker thread, so cancelling the awaiting task does not stop it: the
container appears later and its id is returned to nobody. Without cleanup that is one leaked
container (plus egress proxy and temp dir) per lost lease.
"""
import asyncio
import threading

import pytest

from factory import pipeline_setup as ps
from factory.cycle_input import LoopCycleInput


class _Registry:
    def __init__(self):
        self.registered, self.unregistered = [], []

    def register(self, run_id):
        self.registered.append(run_id)

    def unregister(self, run_id):
        self.unregistered.append(run_id)


def _input():
    return LoopCycleInput(
        TaskId="00000000-0000-0000-0000-000000000001", RunId="00000000-0000-0000-0000-000000000002",
        PinId="00000000-0000-0000-0000-000000000003", ContentHash="abc", CycleNumber=0,
        Closure={"entry_node": "coder", "nodes": [], "edges": []}, Repo="o/r",
        RepoUrl="https://github.com/o/r.git", Description="d", RedisUrl="redis://x",
        ContextServiceUrl="http://x", ProviderEnvVars={},
    )


@pytest.fixture
def sandbox(monkeypatch):
    registry, destroyed = _Registry(), []
    created, release = threading.Event(), threading.Event()

    def slow_create(**_kw):
        created.set()
        release.wait(5)
        return "cid-1", "/tmp/ws-1"

    monkeypatch.setattr(ps, "create_sandbox", slow_create)
    monkeypatch.setattr(ps, "destroy_sandbox", lambda cid, ws: destroyed.append((cid, ws)))
    monkeypatch.setattr(ps, "_run_registry", lambda: registry)
    monkeypatch.setattr(ps, "_sandbox_image", lambda stack: "img")
    monkeypatch.setattr(ps, "collect_sandbox_env", lambda *_a: {})
    monkeypatch.setattr(ps, "rewrite_for_docker_networking", lambda env: None)
    monkeypatch.setattr(ps, "sandbox_egress_allowlist", lambda *a: None)
    monkeypatch.setattr(ps, "_start_branch", lambda inp, state: state)
    return type("S", (), {"registry": registry, "destroyed": destroyed, "created": created, "release": release})


async def _cancel_setup_while_sandbox_is_being_created(sandbox):
    inp = _input()
    state = ps._build_state_from_input(inp, {})
    task = asyncio.create_task(ps._provision_sandbox(inp, state, {}))
    await asyncio.to_thread(sandbox.created.wait, 5)
    task.cancel()
    sandbox.release.set()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_cancelled_setup_destroys_the_sandbox_it_created(sandbox):
    await _cancel_setup_while_sandbox_is_being_created(sandbox)

    assert sandbox.destroyed == [("cid-1", "/tmp/ws-1")]


@pytest.mark.asyncio
async def test_cancelled_setup_unregisters_the_run(sandbox):
    await _cancel_setup_while_sandbox_is_being_created(sandbox)

    assert sandbox.registry.unregistered == ["00000000-0000-0000-0000-000000000002"]


@pytest.mark.asyncio
async def test_setup_that_fails_after_the_sandbox_exists_destroys_it_too(sandbox, monkeypatch):
    sandbox.release.set()

    def broken_branch(inp, state):
        raise RuntimeError("checkout failed")

    monkeypatch.setattr(ps, "_start_branch", broken_branch)
    inp = _input()

    with pytest.raises(RuntimeError, match="checkout failed"):
        await ps._provision_sandbox(inp, ps._build_state_from_input(inp, {}), {})

    assert sandbox.destroyed == [("cid-1", "/tmp/ws-1")]
