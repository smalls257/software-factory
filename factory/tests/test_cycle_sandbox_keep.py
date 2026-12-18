"""A failed run hands its sandbox over only when the orchestrator confirms the run is over."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone

import httpx
import pytest

import factory.cycle_runner as cr
import factory.cycle_sandbox_keep as keep
from factory.agent_workspace.kept_sandbox import KEEP_PARAM, KeptSandbox
from factory.cycle_api_client import CycleApiClient
from factory.node_executor import NodeRunResult
from factory.result import Err, Ok
from factory.tests.test_cycle_runner import _claim
from factory.state import FactoryState

RUN_ID = "11111111-1111-1111-1111-111111111111"
STOP_FAILED = {
    "decision": "stop", "next_cycle": None, "final_status": "failed", "reason": "x", "kept_sandbox_recorded": True,
}
EXPIRES = datetime(2026, 12, 18, 14, 30, 0, tzinfo=timezone.utc)


class _Orchestrator:
    def __init__(self, answer: dict | None = None, *, lose_lease: bool = False, status: int = 200) -> None:
        self.answer = answer or STOP_FAILED
        self.lose_lease = lose_lease
        self.status = status
        self.completed: list[dict] = []
        self.client = CycleApiClient(
            base_url="http://orch.test", client=httpx.AsyncClient(transport=httpx.MockTransport(self._handle)),
        )

    def _handle(self, request: httpx.Request) -> httpx.Response:
        endpoint = request.url.path.rsplit("/", 1)[-1]
        if endpoint == "complete":
            self.completed.append(json.loads(request.content.decode()))
            if self.lose_lease:
                return httpx.Response(409, json={"error": "lease_lost", "detail": "expired"})
            if self.status != 200:
                return httpx.Response(self.status, json={"error": "unavailable", "detail": "restarting"})
            return httpx.Response(200, json=self.answer)
        return httpx.Response(200, json={"cancel_requested": False, "lease_expires_at": "2026-12-12T12:05:00Z"})


class _Lifecycle:
    def __init__(self, monkeypatch, *, container_id: str | None = "cid-1") -> None:
        self.cleaned: list[tuple] = []
        self.kept_calls: list[tuple[str, str]] = []
        self.keep_result = Ok(KeptSandbox("octo-abc", EXPIRES))
        self.can_keep = True

        async def fake_init(inp):
            return FactoryState(task="t", repo="o/r", workspace="/tmp/ws", container_id=container_id, branch="b")

        async def fake_cleanup(cid, ws, run_id=None):
            self.cleaned.append((cid, ws, run_id))

        def fake_keep(sandbox_id, run_id):
            self.kept_calls.append((sandbox_id, run_id))
            if isinstance(self.keep_result, Exception):
                raise self.keep_result
            return self.keep_result

        monkeypatch.setattr(cr, "initialize_cycle_state", fake_init)
        monkeypatch.setattr(cr, "cleanup_cycle_sandbox", fake_cleanup)
        monkeypatch.setattr(keep, "cleanup_cycle_sandbox", fake_cleanup)
        monkeypatch.setattr(keep, "can_keep_sandbox", lambda: self.can_keep)
        monkeypatch.setattr(keep, "keep_sandbox", fake_keep)
        monkeypatch.setattr("factory.cycle_checkpoint.make_publisher", lambda *_a: None)


def _claim_with(param=True, *, absent: bool = False) -> dict:
    claim = _claim()
    if not absent:
        claim["pin"]["bound_params"][KEEP_PARAM] = param
    return claim


async def _run(claim, orch, *, fail: bool = True) -> str:
    async def runner(state, *, run_id, node_config, execution_trust):
        if fail and node_config["node_name"] == "coder":
            return NodeRunResult(patch={"error": "tests failed"})
        return NodeRunResult(patch={})

    return await cr.run_claimed_cycle(claim, orch.client, heartbeat_interval_s=60.0, node_runner=runner)


@pytest.mark.asyncio
async def test_failed_run_with_keep_reports_the_kept_sandbox_and_does_not_destroy_it(monkeypatch):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator()
    assert await _run(_claim_with(), orch) == "failed"
    assert orch.completed[0]["kept_sandbox"] == {"name": "octo-abc", "expires_at": "2026-12-18T14:30:00Z"}
    assert life.kept_calls == [("cid-1", RUN_ID)]
    assert life.cleaned == [(None, None, RUN_ID)]


@pytest.mark.asyncio
async def test_successful_run_never_keeps(monkeypatch):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator({**STOP_FAILED, "final_status": "completed"})
    assert await _run(_claim_with(), orch, fail=False) == "ok"
    assert life.kept_calls == []
    assert orch.completed[0]["kept_sandbox"] is None
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
async def test_keep_not_requested_destroys_as_before(monkeypatch):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator()
    await _run(_claim_with(absent=True), orch)
    assert life.kept_calls == []
    assert orch.completed[0]["kept_sandbox"] is None
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
async def test_kept_mark_is_destroyed_when_the_loop_continues(monkeypatch):
    life = _Lifecycle(monkeypatch)
    orch = _Orchestrator({"decision": "continue", "next_cycle": 1, "final_status": None, "reason": "retry"})
    await _run(_claim_with(), orch)
    assert life.kept_calls == [("cid-1", RUN_ID)]
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
async def test_kept_mark_is_destroyed_when_complete_loses_the_lease(monkeypatch):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator(lose_lease=True)
    assert await _run(_claim_with(), orch) == "cancelled"
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
async def test_a_mode_that_cannot_keep_says_so_in_the_run_error(monkeypatch):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator()
    life.can_keep = False
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "docker")
    await _run(_claim_with(), orch)
    body = orch.completed[0]
    assert body["error"].endswith("sandbox was not kept: sandbox mode 'docker' cannot keep a sandbox")
    assert body["kept_sandbox"] is None
    assert life.kept_calls == []
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [
    subprocess.TimeoutExpired(["gh", "codespace", "edit"], 120),
    subprocess.CalledProcessError(1, ["gh"]),
])
async def test_a_keep_step_that_raises_still_completes_the_run_and_destroys_the_sandbox(monkeypatch, failure):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator()
    life.keep_result = failure
    assert await _run(_claim_with(), orch) == "failed"
    body = orch.completed[0]
    assert body["kept_sandbox"] is None
    assert "sandbox was not kept: " + type(failure).__name__ in body["error"]
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
@pytest.mark.parametrize("recorded", [False, None])
async def test_kept_mark_is_destroyed_unless_the_orchestrator_says_it_stored_it(monkeypatch, caplog, recorded):
    answer = {k: v for k, v in STOP_FAILED.items() if k != "kept_sandbox_recorded"}
    life = _Lifecycle(monkeypatch)
    orch = _Orchestrator(answer if recorded is None else {**answer, "kept_sandbox_recorded": recorded})
    with caplog.at_level("WARNING"):
        await _run(_claim_with(), orch)
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]
    warned = [r for r in caplog.records if getattr(r, "run_id", None) == RUN_ID and "octo-abc" in r.getMessage()]
    assert bool(warned) == (recorded is False)


@pytest.mark.asyncio
@pytest.mark.parametrize("final_status", ["cancelled", "completed"])
async def test_kept_mark_is_destroyed_when_the_orchestrator_ends_the_run_otherwise(monkeypatch, final_status):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator({**STOP_FAILED, "final_status": final_status})
    await _run(_claim_with(), orch)
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
async def test_kept_mark_is_destroyed_when_complete_fails_with_a_server_error(monkeypatch):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator(status=503)
    with pytest.raises(httpx.HTTPStatusError):
        await _run(_claim_with(), orch)
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
async def test_failed_keep_is_appended_to_the_run_error(monkeypatch):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator()
    life.keep_result = Err("rename refused")
    await _run(_claim_with(), orch)
    body = orch.completed[0]
    assert body["error"].endswith("sandbox was not kept: rename refused")
    assert body["error"].startswith("tests failed")
    assert body["failure_reason"]["error"] == body["error"]
    assert body["kept_sandbox"] is None
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
async def test_unusable_param_value_is_reported_not_guessed(monkeypatch):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator()
    await _run(_claim_with("yes"), orch)
    assert "sandbox was not kept" in orch.completed[0]["error"]
    assert "yes" in orch.completed[0]["error"]
    assert life.kept_calls == []
    assert life.cleaned == [("cid-1", "/tmp/ws", RUN_ID)]


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["true", " TRUE "])
async def test_string_true_is_accepted(monkeypatch, value):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator()
    await _run(_claim_with(value), orch)
    assert life.kept_calls == [("cid-1", RUN_ID)]


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [None, False, "false", " False"])
async def test_not_requested_values_never_keep_or_complain(monkeypatch, value):
    life, orch = _Lifecycle(monkeypatch), _Orchestrator()
    await _run(_claim_with(value), orch)
    assert life.kept_calls == []
    assert orch.completed[0]["error"] == "tests failed"


@pytest.mark.asyncio
async def test_no_container_means_nothing_to_keep(monkeypatch):
    life, orch = _Lifecycle(monkeypatch, container_id=None), _Orchestrator()
    await _run(_claim_with(), orch)
    assert life.kept_calls == []
    assert orch.completed[0]["kept_sandbox"] is None
