from __future__ import annotations

import asyncio

import httpx
import respx
from httpx import Response

from factory.catalog_nodes.wait_for_github_workflow import (
    CATALOG_NODE,
    NODE_IMPL,
    REQUIRED_SECRETS,
)
from factory.state import FactoryState


def _state(
    params: dict,
    *,
    token: str | None = "ghp_test",
    workflow_run_id: str | None = None,
) -> FactoryState:
    s = FactoryState(task="poll", repo="o/r")
    ctx: dict = {
        "params": params,
        "secrets": {"GITHUB_TOKEN": token} if token else {},
    }
    if workflow_run_id is not None:
        ctx["workflow_run_id"] = workflow_run_id
    s.lifecycle_context = ctx
    return s


def test_descriptor_declares_writes_and_github_secret():
    assert CATALOG_NODE.name == "wait_for_github_workflow"
    for field in ("workflow_run_id", "workflow_status", "workflow_conclusion", "workflow_url"):
        assert field in CATALOG_NODE.declared_writes
    assert {s.name for s in REQUIRED_SECRETS} == {"GITHUB_TOKEN"}


@respx.mock
def test_happy_path_polls_by_run_id_and_records_success():
    respx.get("https://api.github.com/repos/o/r/actions/runs/12345").mock(
        return_value=Response(
            200,
            json={
                "id": 12345,
                "status": "completed",
                "conclusion": "success",
                "html_url": "https://github.com/o/r/actions/runs/12345",
            },
        )
    )
    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r", "run_id": 12345})))
    assert out.error is None
    assert out.lifecycle_context["workflow_run_id"] == "12345"
    assert out.lifecycle_context["workflow_status"] == "completed"
    assert out.lifecycle_context["workflow_conclusion"] == "success"
    assert out.lifecycle_context["workflow_url"] == "https://github.com/o/r/actions/runs/12345"


@respx.mock
def test_polls_workflow_runs_until_completed():
    route = respx.get("https://api.github.com/repos/o/r/actions/workflows/deploy.yml/runs").mock(
        side_effect=[
            Response(
                200,
                json={"workflow_runs": [{"id": 77, "status": "in_progress", "conclusion": None, "html_url": "https://github.com/o/r/actions/runs/77"}]},
            ),
            Response(
                200,
                json={"workflow_runs": [{"id": 77, "status": "completed", "conclusion": "success", "html_url": "https://github.com/o/r/actions/runs/77"}]},
            ),
        ]
    )
    out = asyncio.run(
        NODE_IMPL.run(_state({"repo": "o/r", "workflow": "deploy.yml", "poll_interval_seconds": 0}))
    )
    assert route.call_count == 2
    assert out.error is None
    assert out.lifecycle_context["workflow_run_id"] == "77"
    assert out.lifecycle_context["workflow_conclusion"] == "success"


@respx.mock
def test_failed_conclusion_sets_error_and_records_fields():
    respx.get("https://api.github.com/repos/o/r/actions/runs/88").mock(
        return_value=Response(
            200,
            json={
                "id": 88,
                "status": "completed",
                "conclusion": "failure",
                "html_url": "https://github.com/o/r/actions/runs/88",
            },
        )
    )
    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r"}, workflow_run_id="88")))
    assert "failure" in (out.error or "")
    assert out.lifecycle_context["workflow_status"] == "completed"
    assert out.lifecycle_context["workflow_conclusion"] == "failure"


@respx.mock
def test_timeout_while_in_progress_sets_error():
    respx.get("https://api.github.com/repos/o/r/actions/runs/55").mock(
        return_value=Response(
            200,
            json={"id": 55, "status": "in_progress", "conclusion": None, "html_url": "https://github.com/o/r/actions/runs/55"},
        )
    )
    out = asyncio.run(
        NODE_IMPL.run(_state({"repo": "o/r", "run_id": 55, "timeout_seconds": 0, "poll_interval_seconds": 0}))
    )
    assert "timed out" in (out.error or "")
    assert out.lifecycle_context["workflow_status"] == "in_progress"


def test_missing_token_fails_fast():
    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r", "workflow": "deploy.yml"}, token=None)))
    assert "GITHUB_TOKEN" in (out.error or "")


def test_missing_workflow_and_run_id_fails_fast():
    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r"})))
    assert "workflow" in (out.error or "")


@respx.mock
def test_4xx_response_propagates_error():
    respx.get("https://api.github.com/repos/o/r/actions/runs/404").mock(
        return_value=Response(404, json={"message": "Not Found"})
    )
    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r", "run_id": 404})))
    assert "404" in (out.error or "")


@respx.mock
def test_transport_error_sets_infra_error_category():
    respx.get("https://api.github.com/repos/o/r/actions/runs/12").mock(
        side_effect=httpx.ConnectError("boom")
    )
    out = asyncio.run(NODE_IMPL.run(_state({"repo": "o/r", "run_id": 12})))
    assert "ConnectError" in (out.error or "")
    assert out.error_category == "infra"
