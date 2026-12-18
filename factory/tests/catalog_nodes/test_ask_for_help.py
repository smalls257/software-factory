from __future__ import annotations

import asyncio
import json

import httpx
import respx
from httpx import Response

from factory.catalog_nodes.ask_for_help import (
    CATALOG_NODE,
    NODE_IMPL,
    REQUIRED_SECRETS,
)
from factory.state import FactoryState

_ORCH = "http://localhost:5085"


def _state(
    params: dict,
    *,
    orchestrator_url: str | None = _ORCH,
    upstream_error: str | None = None,
) -> FactoryState:
    s = FactoryState(task="attention", repo="o/r", task_id="task-1", error=upstream_error)
    ctx: dict = {"params": params, "run_id": "run-1"}
    if orchestrator_url is not None:
        ctx["orchestrator_url"] = orchestrator_url
    s.lifecycle_context = ctx
    return s


def test_descriptor_declares_writes_and_no_secrets():
    assert CATALOG_NODE.name == "ask_for_help"
    assert set(CATALOG_NODE.declared_writes) == {"attention_id", "attention_raised", "error"}
    assert REQUIRED_SECRETS == []


@respx.mock
def test_happy_path_posts_attention_and_records_id():
    route = respx.post(f"{_ORCH}/api/attention").mock(
        return_value=Response(201, json={"id": "att-123"})
    )
    out = asyncio.run(
        NODE_IMPL.run(_state({"message": "Prod health check degraded", "severity": "critical"}))
    )
    assert out.error == "asked for help: Prod health check degraded"
    assert out.lifecycle_context["attention_id"] == "att-123"
    assert out.lifecycle_context["attention_raised"] is True
    sent = json.loads(route.calls[0].request.content)
    assert sent["message"] == "Prod health check degraded"
    assert sent["metadata"]["severity"] == "critical"
    assert sent["task_id"] == "task-1"


@respx.mock
def test_preserves_upstream_error_when_called_on_error_branch():
    respx.post(f"{_ORCH}/api/attention").mock(
        return_value=Response(201, json={"id": "att-999"})
    )
    out = asyncio.run(NODE_IMPL.run(_state({}, upstream_error="non-2xx status 503")))
    assert out.lifecycle_context["attention_id"] == "att-999"
    assert out.lifecycle_context["attention_raised"] is True
    assert out.error == "non-2xx status 503"


@respx.mock
def test_asking_for_help_leaves_the_run_failed_when_no_error_was_set():
    respx.post(f"{_ORCH}/api/attention").mock(return_value=Response(201, json={"id": "att-1"}))
    out = asyncio.run(NODE_IMPL.run(_state({"message": "Need a decision"})))
    assert (out.error or "").startswith("asked for help:")


@respx.mock
def test_existing_error_is_not_overwritten():
    respx.post(f"{_ORCH}/api/attention").mock(return_value=Response(201, json={"id": "att-2"}))
    out = asyncio.run(NODE_IMPL.run(_state({"message": "Need a decision"}, upstream_error="boom")))
    assert out.error == "boom"


def test_missing_message_and_error_fails_fast():
    out = asyncio.run(NODE_IMPL.run(_state({})))
    assert "message" in (out.error or "")
    assert out.lifecycle_context["attention_raised"] is False


@respx.mock
def test_http_error_propagates_status_and_sets_raised_false():
    respx.post(f"{_ORCH}/api/attention").mock(
        return_value=Response(500, json={"detail": "db error"})
    )
    out = asyncio.run(NODE_IMPL.run(_state({"message": "Alert"})))
    assert "500" in (out.error or "")
    assert out.lifecycle_context["attention_raised"] is False


@respx.mock
def test_transport_error_sets_infra_error_category():
    respx.post(f"{_ORCH}/api/attention").mock(side_effect=httpx.ConnectError("down"))
    out = asyncio.run(NODE_IMPL.run(_state({"message": "Alert"})))
    assert "ConnectError" in (out.error or "")
    assert out.error_category == "infra"
    assert out.lifecycle_context["attention_raised"] is False


@respx.mock
def test_orchestrator_url_env_var_overrides_default(monkeypatch):
    monkeypatch.setenv("ORCHESTRATOR_URL", "http://orch.test:5085")
    respx.post("http://orch.test:5085/api/attention").mock(
        return_value=Response(200, json={"id": "att-env"})
    )
    out = asyncio.run(NODE_IMPL.run(_state({"message": "Alert"}, orchestrator_url=None)))
    assert out.error == "asked for help: Alert"
    assert out.lifecycle_context["attention_id"] == "att-env"


@respx.mock
def test_node_without_a_run_id_fails_loudly_instead_of_posting_an_empty_one():
    route = respx.post(f"{_ORCH}/api/attention").mock(return_value=Response(201, json={"id": "x"}))
    state = _state({"message": "help"})
    del state.lifecycle_context["run_id"]
    out = asyncio.run(NODE_IMPL.run(state))
    assert not route.called
    assert "run id" in out.error


@respx.mock
def test_cycle_runner_threads_the_executing_run_id_into_the_attention_post(monkeypatch):
    import factory.node_executor as ne
    monkeypatch.setattr("factory.output_buffer.requests.post", lambda *a, **k: None)
    monkeypatch.setattr(ne, "load_node_function", lambda ref: lambda st: asyncio.run(NODE_IMPL.run(st)))
    route = respx.post(f"{_ORCH}/api/attention").mock(return_value=Response(201, json={"id": "att-1"}))
    state = {"task": "t", "workspace": "/tmp", "task_id": "task-1",
             "lifecycle_context": {"orchestrator_url": _ORCH}}
    config = {"node_name": "ask_for_help", "node_type": "gate", "function_ref": "x.y",
              "params": {"message": "stuck"}}
    asyncio.run(ne.run_cycle_node(state, run_id="b95549bd-00e8-441a-8e04-051d31a5fb1a", node_config=config))
    assert json.loads(route.calls[0].request.content)["run_id"] == "b95549bd-00e8-441a-8e04-051d31a5fb1a"


@respx.mock
def test_node_without_a_task_id_fails_loudly_instead_of_posting_an_empty_one():
    route = respx.post(f"{_ORCH}/api/attention").mock(return_value=Response(201, json={"id": "x"}))
    state = _state({"message": "help"})
    state.task_id = None
    out = asyncio.run(NODE_IMPL.run(state))
    assert not route.called
    assert "task id" in out.error
