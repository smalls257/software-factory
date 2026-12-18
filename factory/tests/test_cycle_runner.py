"""Fast unit tests for factory/cycle_runner.py using an HTTP MockTransport stub."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

import factory.cycle_runner as cr
from factory.cycle_api_client import CycleApiClient
from factory.node_executor import NodeRunResult
from factory.state import FactoryState


def _closure(*, with_gate: bool = False) -> dict:
    nodes = [
        {"id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {}},
        {"id": "pr", "kind": "action", "name": "pr", "version": 1, "config": {"function_ref": "x:pr"}},
    ]
    edges = [
        {"source": "coder", "target": "pr", "condition": {"field": "error", "op": "is_null"}},
    ]
    if with_gate:
        nodes.extend([
            {"id": "human_gate", "kind": "action", "name": "human_gate", "version": 1,
             "config": {"suspends": True, "function_ref": "x:gate"}},
            {"id": "auto_merge", "kind": "action", "name": "auto_merge", "version": 1,
             "config": {"function_ref": "x:merge"}},
        ])
        edges.extend([
            {"source": "pr", "target": "human_gate", "condition": {"field": "error", "op": "is_null"}},
            {"source": "human_gate", "target": "auto_merge", "condition": {"field": "gate_passed", "op": "eq", "value": True}},
            {"source": "auto_merge", "target": "END", "condition": {"always": True}},
        ])
    else:
        edges.append({"source": "pr", "target": "END", "condition": {"field": "error", "op": "is_null"}})
    return {"entry_node": "coder", "nodes": nodes, "edges": edges, "outputs": ["pr_url"]}


def _claim(*, with_gate: bool = False, resume_node_id: str | None = None, state_json: dict | None = None) -> dict:
    return {
        "run_id": "11111111-1111-1111-1111-111111111111",
        "cycle_number": 0,
        "lease_token": "99999999-9999-9999-9999-999999999999",
        "lease_expires_at": "2026-12-12T12:00:00Z",
        "task_id": "22222222-2222-2222-2222-222222222222",
        "pin_id": "33333333-3333-3333-3333-333333333333",
        "pin_content_hash": "deadbeef",
        "pin": {
            "loop": {"name": "sf-acceptance", "version": 4},
            "bound_params": {"stack": "dotnet"},
            "closure": _closure(with_gate=with_gate),
        },
        "resume_node_id": resume_node_id,
        "state_json": state_json or {},
        "carry": {},
        "repo": "org/repo",
        "repo_url": None,
        "source_branch": "main",
        "project_id": None,
        "description": "implement feature",
        "github_issue_number": None,
        "jira_issue_key": None,
        "agent_config": [],
    }


class _OrchestratorStub:
    def __init__(self, *, cancel_on_heartbeat: bool = False, lose_lease_on_heartbeat: bool = False) -> None:
        self.events: list[tuple[str, dict]] = []
        self.cancel_on_heartbeat = cancel_on_heartbeat
        self.lose_lease_on_heartbeat = lose_lease_on_heartbeat
        self.client = CycleApiClient(
            base_url="http://orch.test",
            client=httpx.AsyncClient(transport=httpx.MockTransport(self._handle)),
        )

    def _handle(self, request: httpx.Request) -> httpx.Response:
        endpoint = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content.decode()) if request.content else {}
        self.events.append((endpoint, body))
        if endpoint == "heartbeat" and self.lose_lease_on_heartbeat:
            return httpx.Response(409, json={"error": "lease_lost", "detail": "expired"})
        if endpoint == "heartbeat":
            return httpx.Response(200, json={"cancel_requested": self.cancel_on_heartbeat, "lease_expires_at": "2026-12-12T12:05:00Z"})
        if endpoint == "checkpoint":
            return httpx.Response(200, json={"cancel_requested": False, "lease_expires_at": "2026-12-12T12:05:00Z"})
        if endpoint == "suspend-gate":
            return httpx.Response(204)
        if endpoint == "complete":
            return httpx.Response(200, json={"decision": "stop", "next_cycle": None, "final_status": "completed", "reason": "ok"})
        return httpx.Response(404)


def _stub_lifecycle(monkeypatch, *, container_id: str | None = "cid-1", workspace: str = "/tmp/ws"):
    cleaned: list[tuple[str | None, str | None, str | None]] = []

    async def fake_init(inp):
        state = FactoryState(
            task=inp.Description, repo=inp.Repo, workspace=workspace,
            container_id=container_id, branch="agent/b",
        )
        if inp.StateJson:
            restored = {k: v for k, v in inp.StateJson.items() if k in FactoryState.model_fields}
            restored.pop("container_id", None)
            restored.pop("workspace", None)
            state = state.model_copy(update=restored)
        return state

    async def fake_cleanup(cid, ws, run_id=None):
        cleaned.append((cid, ws, run_id))

    monkeypatch.setattr(cr, "initialize_cycle_state", fake_init)
    monkeypatch.setattr(cr, "cleanup_cycle_sandbox", fake_cleanup)
    monkeypatch.setattr("factory.cycle_checkpoint.make_publisher", lambda *_a: None)
    return cleaned


@pytest.mark.asyncio
async def test_cycle_walks_checkpoints_and_completes(monkeypatch):
    cleaned = _stub_lifecycle(monkeypatch)
    stub = _OrchestratorStub()
    ran: list[str] = []

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        nid = node_config["node_name"]
        ran.append(nid)
        if nid == "pr":
            return NodeRunResult(patch={"pr_url": "https://github.com/org/repo/pull/7"}, metadata={"m": 1})
        return NodeRunResult(patch={"last_commit_sha": "abc123"}, agent_output="coder ok")

    outcome = await cr.run_claimed_cycle(_claim(), stub.client, heartbeat_interval_s=60.0, node_runner=fake_runner)

    assert outcome == "ok"
    assert ran == ["coder", "pr"]
    checkpoints = [b for kind, b in stub.events if kind == "checkpoint"]
    assert [(c["node_id"], c["next_node_id"]) for c in checkpoints] == [("coder", "pr"), ("pr", None)]
    assert checkpoints[0]["commit_sha"] == "abc123"
    assert checkpoints[1]["pr_url"] == "https://github.com/org/repo/pull/7"
    completes = [b for kind, b in stub.events if kind == "complete"]
    assert len(completes) == 1
    assert completes[0]["outcome"] == "ok"
    assert completes[0]["outputs"] == {"pr_url": "https://github.com/org/repo/pull/7"}
    assert len(cleaned) == 1


@pytest.mark.asyncio
async def test_resume_from_checkpointed_node_skips_prior_nodes(monkeypatch):
    _stub_lifecycle(monkeypatch, container_id="fresh-cid", workspace="/tmp/fresh")
    stub = _OrchestratorStub()
    ran: list[str] = []

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        ran.append(node_config["node_name"])
        assert state["container_id"] == "fresh-cid"
        assert state["last_commit_sha"] == "prior-sha"
        return NodeRunResult(patch={"pr_url": "https://github.com/org/repo/pull/9"})

    claim = _claim(resume_node_id="pr", state_json={"last_commit_sha": "prior-sha", "container_id": "dead-cid"})
    outcome = await cr.run_claimed_cycle(claim, stub.client, heartbeat_interval_s=60.0, node_runner=fake_runner)

    assert outcome == "ok"
    assert ran == ["pr"]


@pytest.mark.asyncio
async def test_suspend_gate_tears_down_sandbox_before_suspending(monkeypatch):
    cleaned = _stub_lifecycle(monkeypatch, container_id="cid-gate", workspace="/tmp/gate")
    stub = _OrchestratorStub()
    order: list[str] = []

    async def fake_cleanup(cid, ws, run_id=None):
        order.append("cleanup")
        cleaned.append((cid, ws, run_id))

    orig_suspend = stub.client.suspend_gate

    async def tracked_suspend(run_id, cycle, payload):
        order.append("suspend")
        return await orig_suspend(run_id, cycle, payload)

    monkeypatch.setattr(cr, "cleanup_cycle_sandbox", fake_cleanup)
    monkeypatch.setattr(stub.client, "suspend_gate", tracked_suspend)

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        if node_config["node_name"] == "pr":
            return NodeRunResult(patch={"pr_url": "https://github.com/org/repo/pull/10"})
        return NodeRunResult(patch={})

    outcome = await cr.run_claimed_cycle(
        _claim(with_gate=True), stub.client, heartbeat_interval_s=60.0, node_runner=fake_runner,
    )

    assert outcome == "suspended"
    assert order == ["cleanup", "suspend"]
    assert len(cleaned) == 1  # idempotent teardown
    assert not any(kind == "complete" for kind, _ in stub.events)


@pytest.mark.asyncio
async def test_resumed_gate_with_approval_continues_to_auto_merge(monkeypatch):
    _stub_lifecycle(monkeypatch)
    stub = _OrchestratorStub()
    ran: list[str] = []

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        ran.append(node_config["node_name"])
        return NodeRunResult(patch={"pr_merged": True})

    claim = _claim(
        with_gate=True,
        resume_node_id="human_gate",
        state_json={
            "pr_url": "https://github.com/org/repo/pull/10",
            "gate_decision": {"approved": True, "reason": "LGTM"},
        },
    )
    outcome = await cr.run_claimed_cycle(claim, stub.client, heartbeat_interval_s=60.0, node_runner=fake_runner)

    assert outcome == "ok"
    assert ran == ["auto_merge"]
    checkpoints = [b for kind, b in stub.events if kind == "checkpoint"]
    assert checkpoints[0]["node_id"] == "human_gate"
    assert checkpoints[0]["next_node_id"] == "auto_merge"
    assert "gate_decision" not in checkpoints[0]["state_json"]


@pytest.mark.asyncio
async def test_heartbeat_cancel_aborts_inflight_node_and_cleans_sandbox(monkeypatch):
    cleaned = _stub_lifecycle(monkeypatch, container_id="cid-cancel", workspace="/tmp/cancel")
    stub = _OrchestratorStub(cancel_on_heartbeat=True)
    cancelled = asyncio.Event()

    async def slow_runner(state, *, run_id, node_config, execution_trust):
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return NodeRunResult(patch={})

    outcome = await cr.run_claimed_cycle(
        _claim(), stub.client, heartbeat_interval_s=0.01, node_runner=slow_runner,
    )

    assert outcome == "cancelled"
    assert cancelled.is_set()
    assert len(cleaned) == 1
    assert not any(kind == "complete" for kind, _ in stub.events)


@pytest.mark.asyncio
async def test_unrouted_node_failure_completes_cycle_as_failed(monkeypatch):
    _stub_lifecycle(monkeypatch)
    stub = _OrchestratorStub()

    async def failing_runner(state, *, run_id, node_config, execution_trust):
        return NodeRunResult(patch={"error": "build broken"})

    outcome = await cr.run_claimed_cycle(
        _claim(), stub.client, heartbeat_interval_s=60.0, node_runner=failing_runner,
    )

    assert outcome == "failed"
    completes = [b for kind, b in stub.events if kind == "complete"]
    assert len(completes) == 1
    assert completes[0]["outcome"] == "failed"
    assert completes[0]["terminal_node"] == "coder"
    assert completes[0]["error"] == "build broken"


@pytest.mark.asyncio
async def test_setup_non_retryable_error_completes_cycle_failed_immediately(monkeypatch):
    stub = _OrchestratorStub()

    async def fail_init(_inp):
        raise cr.NonRetryableCycleError("No provider env vars")

    monkeypatch.setattr(cr, "initialize_cycle_state", fail_init)

    outcome = await cr.run_claimed_cycle(_claim(), stub.client, heartbeat_interval_s=60.0)

    assert outcome == "failed"
    completes = [b for kind, b in stub.events if kind == "complete"]
    assert len(completes) == 1
    assert completes[0]["outcome"] == "failed"
    assert "NonRetryableCycleError: No provider env vars" in completes[0]["error"]


@pytest.mark.asyncio
async def test_slow_setup_renews_the_lease_so_a_big_clone_cannot_lose_it(monkeypatch):
    stub = _OrchestratorStub()

    async def slow_init(_inp):
        await asyncio.sleep(0.2)
        raise cr.NonRetryableCycleError("clone finished badly")

    monkeypatch.setattr(cr, "initialize_cycle_state", slow_init)

    await cr.run_claimed_cycle(_claim(), stub.client, heartbeat_interval_s=0.05)

    kinds = [kind for kind, _ in stub.events]
    assert kinds.count("heartbeat") >= 2, "setup must heartbeat like node execution does"
    assert kinds[-1] == "complete", "the setup failure is still reported, after the heartbeats"


@pytest.mark.asyncio
async def test_lease_lost_during_setup_stops_setup_without_completing(monkeypatch):
    stub = _OrchestratorStub(lose_lease_on_heartbeat=True)
    setup_cancelled = asyncio.Event()

    async def endless_init(_inp):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            setup_cancelled.set()
            raise

    monkeypatch.setattr(cr, "initialize_cycle_state", endless_init)

    outcome = await cr.run_claimed_cycle(_claim(), stub.client, heartbeat_interval_s=0.05)

    assert outcome == "cancelled"
    assert setup_cancelled.is_set()
    assert not [1 for kind, _ in stub.events if kind == "complete"]


def _nested_claim(*, with_child_gate: bool = False) -> dict:
    child_nodes = [
        {"id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {}},
        {"id": "pr", "kind": "action", "name": "pr", "version": 59, "config": {"function_ref": "x:pr"}},
    ]
    child_edges = [
        {"source": "coder", "target": "pr", "condition": {"field": "error", "op": "is_null"}},
    ]
    if with_child_gate:
        child_nodes.append({
            "id": "human_gate", "kind": "action", "name": "human_gate", "version": 60,
            "config": {"suspends": True, "function_ref": "x:gate"},
        })
        child_edges.extend([
            {"source": "pr", "target": "human_gate", "condition": {"field": "error", "op": "is_null"}},
            {"source": "human_gate", "target": "END", "condition": {"field": "error", "op": "is_null"}},
        ])
    else:
        child_edges.append({"source": "pr", "target": "END", "condition": {"field": "error", "op": "is_null"}})

    claim = _claim()
    claim["pin"]["closure"] = {
        "entry_node": "single_pass",
        "nodes": [
            {
                "id": "single_pass",
                "kind": "loop",
                "name": "single_pass",
                "version": 1,
                "config": {},
                "closure": {
                    "entry_node": "coder",
                    "nodes": child_nodes,
                    "edges": child_edges,
                    "outputs": ["pr_url"],
                },
            },
            {"id": "classify_pr", "kind": "action", "name": "classify_pr", "version": 65, "config": {"function_ref": "x:classify"}},
        ],
        "edges": [
            {"source": "single_pass", "target": "classify_pr", "condition": {"field": "error", "op": "is_null"}},
            {"source": "classify_pr", "target": "END", "condition": {"field": "error", "op": "is_null"}},
        ],
        "outputs": ["pr_url", "pr_classification"],
    }
    return claim


@pytest.mark.asyncio
async def test_cycle_runner_executes_nested_loop_and_scopes_outputs(monkeypatch):
    _stub_lifecycle(monkeypatch)
    stub = _OrchestratorStub()
    ran: list[str] = []

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        name = node_config["node_name"]
        ran.append(name)
        if name == "coder":
            return NodeRunResult(patch={"last_commit_sha": "child-sha", "lines_changed": 42}, agent_output="child coder")
        if name == "pr":
            return NodeRunResult(patch={"pr_url": "https://github.com/org/repo/pull/42"})
        assert state["last_commit_sha"] == "child-sha"  # the workspace is shared
        assert state["lines_changed"] == 0  # the child never declared it
        assert state["pr_url"] == "https://github.com/org/repo/pull/42"
        return NodeRunResult(patch={"pr_classification": "auto_merge"})

    outcome = await cr.run_claimed_cycle(
        _nested_claim(), stub.client, heartbeat_interval_s=60.0, node_runner=fake_runner,
    )

    assert outcome == "ok"
    assert ran == ["coder", "pr", "classify_pr"]
    completes = [b for kind, b in stub.events if kind == "complete"]
    assert completes[0]["outputs"] == {
        "pr_url": "https://github.com/org/repo/pull/42",
        "pr_classification": "auto_merge",
    }


@pytest.mark.asyncio
async def test_finish_cycle_finalizes_langfuse_trace_before_teardown_flush(monkeypatch):
    import time
    from factory import observability
    from factory.state import RunStatus

    call_order: list[str] = []
    finalized_states: list[FactoryState] = []

    async def fake_init(inp):
        return FactoryState(
            task=inp.Description,
            repo=inp.Repo,
            workspace="/tmp/ws",
            container_id="cid-1",
            branch="agent/b",
            trace_id="trace-final-1",
            start_ms=(time.monotonic_ns() // 1_000_000) - 250,
            status=RunStatus.RUNNING,
        )

    async def fake_cleanup(cid, ws, run_id=None):
        call_order.append("flush")

    def fake_finalize(state):
        call_order.append("finalize")
        finalized_states.append(state)

    monkeypatch.setattr(cr, "initialize_cycle_state", fake_init)
    monkeypatch.setattr(cr, "cleanup_cycle_sandbox", fake_cleanup)
    monkeypatch.setattr("factory.cycle_checkpoint.make_publisher", lambda *_a: None)
    monkeypatch.setattr(observability, "finalize_trace", fake_finalize)

    stub = _OrchestratorStub()

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        return NodeRunResult(patch={"pr_url": "https://github.com/org/repo/pull/99"})

    outcome = await cr.run_claimed_cycle(_claim(), stub.client, heartbeat_interval_s=60.0, node_runner=fake_runner)

    assert outcome == "ok"
    assert call_order == ["finalize", "flush"]
    assert len(finalized_states) == 1
    assert finalized_states[0].status == RunStatus.COMPLETED
    assert finalized_states[0].total_duration_ms >= 200
    assert finalized_states[0].trace_id == "trace-final-1"


@pytest.mark.asyncio
async def test_every_node_is_told_which_cycle_it_runs_in(monkeypatch):
    _stub_lifecycle(monkeypatch)
    stub = _OrchestratorStub()
    seen: list[int | None] = []

    async def fake_runner(state, *, run_id, node_config, execution_trust):
        seen.append(node_config.get("cycle_number"))
        return NodeRunResult(patch={"last_commit_sha": "abc123", "pr_url": "https://github.com/org/repo/pull/7"})

    claim = {**_claim(), "cycle_number": 4}
    await cr.run_claimed_cycle(claim, stub.client, heartbeat_interval_s=60.0, node_runner=fake_runner)

    assert seen and set(seen) == {4}
