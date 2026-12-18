"""An action receives the secrets it declares, and nothing that is saved contains them."""

from __future__ import annotations

import json

import pytest

import factory.action_secrets as action_secrets
import factory.node_executor as node_executor
from factory.secrets.mapping_source import MappingSecretSource

_DECLARED = [{"name": "GITHUB_TOKEN", "required": True, "scope_kind": "project"}]


async def _run(monkeypatch, *, source, declared):
    seen = {}

    def action(state):
        seen.update(state.lifecycle_context.get("secrets") or {})
        return {"lifecycle_context": {**state.lifecycle_context, "workflow_run_id": "7"}}

    monkeypatch.setattr("factory.secrets.resolution._platform_token", source)
    monkeypatch.setattr("factory.secrets.chain._worker_source", MappingSecretSource({"ssh_deploy_key": "deploy-value"}, kind="env"))
    monkeypatch.setattr(node_executor, "_resolve_node_callable", lambda _ref: action)
    config = {"node_name": "start", "node_type": "action", "function_ref": "x:y",
              "params": {"workflow": "deploy.yml"}, "required_secrets": declared}
    result = await node_executor.run_cycle_node({"task": "t", "repo": "o/r"}, run_id="r", node_config=config)
    return seen, result


@pytest.mark.asyncio
async def test_a_declared_secret_reaches_the_action_and_is_not_saved(monkeypatch):
    seen, result = await _run(monkeypatch, source=lambda: "s3cret", declared=_DECLARED)
    assert seen == {"GITHUB_TOKEN": "s3cret"}
    assert result.patch["lifecycle_context"]["workflow_run_id"] == "7"
    assert "s3cret" not in json.dumps(result.patch, default=str)


@pytest.mark.asyncio
async def test_an_undeclared_secret_is_not_handed_over(monkeypatch):
    seen, _ = await _run(monkeypatch, source=lambda: "s3cret", declared=[])
    assert seen == {}


@pytest.mark.asyncio
async def test_a_secret_that_cannot_be_fetched_fails_the_run_and_names_it(monkeypatch):
    def refuse():
        raise RuntimeError("no GitHub identity")

    with pytest.raises(RuntimeError, match="GITHUB_TOKEN") as raised:
        await _run(monkeypatch, source=refuse, declared=_DECLARED)
    assert "no GitHub identity" in str(raised.value)


@pytest.mark.asyncio
async def test_a_declared_non_platform_secret_comes_from_the_worker_store(monkeypatch):
    declared = [{"name": "SSH_DEPLOY_KEY", "required": True, "scope_kind": "project"}]
    seen, _ = await _run(monkeypatch, source=lambda: "unused", declared=declared)
    assert seen == {"SSH_DEPLOY_KEY": "deploy-value"}
