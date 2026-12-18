"""A pin names every worker secret its closure needs, and never carries a value."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.loop_payload import normalize_loop_payload
from src.core.secret_requirements import closure_secret_requirements
from src.core.secret_view import declaration_problem, execution_environment_problem, present_closure
from src.implementations.pin_repository import closure_content_hash
from src.implementations.pin_required_secrets import with_required_secrets
from src.routers.pins import router

SENTINEL = "sentinel-0123456789abcdef0123456789abcdef"


def _agent(name, provider_env, mcp=None, declared=None):
    config = {"resolved_provider": {"id": "hosted", "agent_provider": "x", "env_vars": provider_env, "engines": {}},
              "resolved_artifacts": {"mcp_servers": mcp or []}}
    if declared:
        config["execution_environment"] = {"required_secrets": declared}
    return {"id": name, "kind": "agent", "name": name, "version": 4, "config": config}


def _action():
    return {"id": "open_pull_request", "kind": "action", "name": "open_pull_request", "version": 1,
            "config": {"required_secrets": [{"name": "GITHUB_TOKEN", "scope_kind": "global", "required": True}]}}


def _closure():
    nested_mcp = [{"name": "gh", "transport": "sse", "env_vars": {}, "headers": {"Authorization": "secret://Gh_Auth"}}]
    inner = {"nodes": [_agent("reviewer", {"MODEL_API_KEY": "secret://model_api_key"}, mcp=nested_mcp)]}
    return {"nodes": [_agent("coder", {"MODEL_API_KEY": "secret://model_api_key"}),
                      _action(), {"id": "inner", "kind": "loop", "name": "inner", "version": 1, "closure": inner}]}


def test_cut_lists_provider_nested_mcp_and_action_secrets_sorted_with_declared_by():
    required = closure_secret_requirements(_closure())
    assert [r["name"] for r in required] == sorted(r["name"] for r in required)
    by_name = {r["name"]: r["declared_by"] for r in required}
    assert by_name["model_api_key"] == ["provider:hosted#MODEL_API_KEY"]
    assert by_name["github_token"] == ["action:open_pull_request@1"]
    assert by_name["gh_auth"] == ["mcp:gh#Authorization"]


def test_agent_declared_secret_is_attributed_to_the_agent():
    closure = {"nodes": [_agent("coder", {}, declared=[{"name": "SSH_DEPLOY_KEY"}])]}
    assert closure_secret_requirements(closure) == [{"name": "ssh_deploy_key", "declared_by": ["agent:coder@4"]}]


def test_loop_declared_secret_is_attributed_to_the_loop():
    required = closure_secret_requirements({"nodes": []}, loop_declared=[{"name": "STAGING_HOST"}], loop_label="loop:ship@2")
    assert required == [{"name": "staging_host", "declared_by": ["loop:ship@2"]}]


def test_required_secrets_are_part_of_the_content_hash():
    base = _closure()
    with_secrets = with_required_secrets(base)
    assert "required_secrets" in with_secrets and "required_secrets" not in base
    assert closure_content_hash(with_secrets) != closure_content_hash(base)


def test_cut_is_idempotent_over_its_own_output():
    once = with_required_secrets(_closure())
    assert with_required_secrets(once) == once


def test_present_closure_withholds_legacy_literals_planted_by_direct_sql():
    mcp = [{"name": "gh", "transport": "sse", "env_vars": {"GITHUB_TOKEN": SENTINEL}, "headers": {}}]
    closure = {"nodes": [_agent("coder", {"MODEL_API_KEY": SENTINEL}, mcp=mcp)]}
    assert SENTINEL not in str(present_closure(closure))


class FakePinRepo:
    async def get_pin(self, pin_id):
        mcp = [{"name": "gh", "transport": "sse", "env_vars": {"GITHUB_TOKEN": SENTINEL}, "headers": {}}]
        return {"id": pin_id, "closure": {"nodes": [_agent("coder", {"MODEL_API_KEY": SENTINEL}, mcp=mcp)]}}


def test_get_pin_never_shows_a_literal():
    app = FastAPI()
    app.include_router(router)
    app.state.pin_repo = FakePinRepo()
    res = TestClient(app).get("/pins/p1")
    assert res.status_code == 200 and SENTINEL not in res.text


# ── declarations on agents and loops ─────────────────────────────────────────

def test_loop_declared_secrets_are_copied_into_the_graph_like_execution_mode():
    out = normalize_loop_payload({"required_secrets": [{"name": "STAGING_HOST"}], "graph": {"nodes": []}})
    assert out["graph"]["required_secrets"] == [{"name": "STAGING_HOST"}]


@pytest.mark.parametrize("bad", ["1x", "has-dash", ""])
def test_a_declared_name_must_match_the_name_grammar(bad):
    assert declaration_problem([{"name": bad}]) is not None


def test_a_declared_name_that_is_valid_passes():
    assert declaration_problem([{"name": "SSH_DEPLOY_KEY"}, {"name": "x"}]) is None


def test_execution_environment_literal_is_named_by_key_not_value():
    problem = execution_environment_problem({"readonly": ["."], "env": {"DEPLOY_TOKEN": SENTINEL}})
    assert problem and "DEPLOY_TOKEN" in problem and SENTINEL not in problem


def test_execution_environment_with_references_passes():
    assert execution_environment_problem({"env": {"DEPLOY_TOKEN": "secret://deploy_token"}}) is None


def _agent_client():
    from src.implementations.agent_definition_repository import Ok
    from src.routers.agent_definitions import router as agents_router

    class _Registry:
        async def publish_agent_definition(self, definition):
            self.stored = definition
            return Ok({**definition, "version": 1})

    app = FastAPI()
    app.include_router(agents_router)
    app.state.agent_definition_repo = _Registry()
    return TestClient(app), app.state.agent_definition_repo


_AGENT = {"name": "a", "model_binding": {"model": "m"}, "prompt": {"system": "s", "task_template": "t"}}


def test_agent_publish_folds_declared_secrets_into_execution_environment():
    client, registry = _agent_client()
    res = client.post("/agent-definitions", json={**_AGENT, "required_secrets": [{"name": "SSH_DEPLOY_KEY", "description": "d"}]})
    assert res.status_code == 200
    assert registry.stored["execution_environment"]["required_secrets"][0]["name"] == "SSH_DEPLOY_KEY"
    assert "required_secrets" not in registry.stored


def test_agent_publish_refuses_a_bad_declared_name_and_a_literal_in_the_environment():
    client, _ = _agent_client()
    assert client.post("/agent-definitions", json={**_AGENT, "required_secrets": [{"name": "bad-name"}]}).status_code == 422
    res = client.post("/agent-definitions", json={**_AGENT, "execution_environment": {"env": {"X_TOKEN": SENTINEL}}})
    assert res.status_code == 422 and SENTINEL not in res.text
