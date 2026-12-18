"""A crashed run saves its unfinished work before the sandbox is removed."""

from __future__ import annotations

import pytest

import factory.cycle_runner as cr
from factory.node_executor import NodeRunResult
from factory.tests.test_cycle_runner import _claim, _OrchestratorStub, _stub_lifecycle

_SAVE = {"id": "save", "kind": "action", "name": "publish_failed_work", "version": 1, "config": {"function_ref": "x:save"}}


def _crash_claim(*, nested: bool = False, saves: bool = True) -> dict:
    claim = _claim()
    closure = claim["pin"]["closure"]
    nodes = closure["nodes"]
    if nested or saves:
        target = "build" if nested else "save"
        closure["edges"].append(
            {"source": "coder", "target": target, "condition": {"field": "error", "op": "is_not_null"}})
    if nested:
        nodes.append({"id": "build", "kind": "loop", "name": "build", "version": 1,
                      "closure": {"entry_node": "save", "nodes": [_SAVE], "edges": [], "outputs": []}})
    elif saves:
        nodes.append(_SAVE)
    return claim


async def _run(monkeypatch, claim, *, save):
    order = []
    _stub_lifecycle(monkeypatch)

    async def cleanup(*_a, **_k):
        order.append("sandbox removed")

    async def runner(state, *, run_id, node_config, execution_trust):
        if state.get("error") is None:
            raise RuntimeError("agent process died")
        order.append(f"saved after {state['error']}")
        return save()

    monkeypatch.setattr(cr, "cleanup_cycle_sandbox", cleanup)
    stub = _OrchestratorStub()
    outcome = await cr.run_claimed_cycle(claim, stub.client, node_runner=runner)
    return outcome, order, next(body for name, body in stub.events if name == "complete")


def _saved():
    return NodeRunResult(patch={})


@pytest.mark.asyncio
@pytest.mark.parametrize("nested", [False, True])
async def test_work_is_saved_before_the_sandbox_is_removed(monkeypatch, nested):
    outcome, order, completed = await _run(monkeypatch, _crash_claim(nested=nested), save=_saved)
    assert outcome == "failed"
    assert order == ["saved after RuntimeError: agent process died", "sandbox removed"]
    assert "agent process died" in str(completed)


@pytest.mark.asyncio
async def test_a_failed_save_is_reported_beside_the_crash(monkeypatch):
    def refuse():
        raise OSError("disk full")

    _, order, completed = await _run(monkeypatch, _crash_claim(), save=refuse)
    assert "agent process died" in str(completed) and "not saved: OSError: disk full" in str(completed)
    assert order[-1] == "sandbox removed"


@pytest.mark.asyncio
async def test_a_loop_without_the_step_publishes_nothing(monkeypatch):
    _, order, _ = await _run(monkeypatch, _crash_claim(saves=False), save=_saved)
    assert order == ["sandbox removed"]
