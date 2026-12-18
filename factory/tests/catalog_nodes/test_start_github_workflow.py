from __future__ import annotations
import asyncio
import httpx
import respx
from httpx import Response

from factory.catalog_nodes.start_github_workflow import (
    CATALOG_NODE, NODE_IMPL, REQUIRED_SECRETS,
)
from factory.state import FactoryState


def _state(params: dict, token: str | None = "ghp_x") -> FactoryState:
    s = FactoryState(task="dispatch", repo="o/r")
    s.lifecycle_context = {
        "params": params,
        "secrets": {"GITHUB_TOKEN": token} if token else {},
    }
    return s


def test_descriptor_declares_workflow_run_id():
    assert "workflow_run_id" in CATALOG_NODE.declared_writes
    names = {s.name for s in REQUIRED_SECRETS}
    assert "GITHUB_TOKEN" in names


@respx.mock
def test_happy_path_dispatches_and_writes_run_id():
    respx.post(
        "https://api.github.com/repos/o/r/actions/workflows/deploy.yml/dispatches"
    ).mock(return_value=Response(200, json={"workflow_run_id": 4711}))

    out = asyncio.run(NODE_IMPL.run(_state({
        "repo": "o/r", "workflow": "deploy.yml", "ref": "main",
        "inputs": {"env": "dev"},
    })))
    assert out.error is None
    assert out.lifecycle_context["workflow_run_id"] == "4711"


def test_missing_token_fails_fast():
    out = asyncio.run(NODE_IMPL.run(_state({
        "repo": "o/r", "workflow": "deploy.yml", "ref": "main",
    }, token=None)))
    assert "GITHUB_TOKEN" in (out.error or "")


@respx.mock
def test_4xx_response_propagates_error():
    respx.post(
        "https://api.github.com/repos/o/r/actions/workflows/deploy.yml/dispatches"
    ).mock(return_value=Response(404, json={"message": "not found"}))

    out = asyncio.run(NODE_IMPL.run(_state({
        "repo": "o/r", "workflow": "deploy.yml", "ref": "main",
    })))
    assert "404" in (out.error or "") or "not found" in (out.error or "")


@respx.mock
def test_transport_error_sets_state_error_and_does_not_write_run_id():
    respx.post(
        "https://api.github.com/repos/o/r/actions/workflows/deploy.yml/dispatches"
    ).mock(side_effect=httpx.ConnectError("boom"))

    out = asyncio.run(NODE_IMPL.run(_state({
        "repo": "o/r", "workflow": "deploy.yml", "ref": "main",
    })))
    assert "ConnectError" in (out.error or "")
    assert "workflow_run_id" not in (out.lifecycle_context or {})


@respx.mock
def test_repo_and_ref_come_from_the_run_when_not_given():
    route = respx.post(
        "https://api.github.com/repos/o/r/actions/workflows/deploy.yml/dispatches"
    ).mock(return_value=Response(200, json={"workflow_run_id": 1}))

    out = asyncio.run(NODE_IMPL.run(_state({"workflow": "deploy.yml"})))

    assert out.error is None
    assert b'"ref":"main"' in route.calls[0].request.content.replace(b" ", b"")


@respx.mock
def test_an_unnamed_run_is_an_error_not_a_guess():
    respx.post(
        "https://api.github.com/repos/o/r/actions/workflows/deploy.yml/dispatches"
    ).mock(return_value=Response(204))

    out = asyncio.run(NODE_IMPL.run(_state({"workflow": "deploy.yml"})))

    assert "did not say which run" in out.error
