"""GET /secret-requirements: every name the active registry declares, once, with who asked."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models import CatalogNode, McpServer, McpTransport, SecretReq
from src.routers.secret_requirements import router
from tests.test_provider_secret_refs import _row


class _Providers:
    async def list_providers(self):
        row = _row("hosted", {"MODEL_API_KEY": "secret://Model_API_Key", "H": "x"})
        return [row, {**row, "id": "off", "is_active": False}]


class _Mcp:
    async def list_all(self, *, is_active=None):
        assert is_active is True
        return [McpServer(name="gh", transport=McpTransport.SSE, headers={"Authorization": "secret://gh_auth"},
                          env_vars={"K": "secret://model_api_key"})]


class _Agents:
    async def list_agent_definitions(self, namespace="local"):
        old = {"name": "coder", "version": 1, "is_active": True, "execution_environment": {"required_secrets": [{"name": "OLD_ONE"}]}}
        new = {"name": "coder", "version": 2, "is_active": True, "execution_environment": {"required_secrets": [{"name": "SSH_DEPLOY_KEY"}]}}
        return [new, old]


class _Loops:
    async def list_loops(self, namespace="local"):
        return [{"name": "ship", "latest_version": 3}]

    async def get_loop_version(self, name, namespace="local", version=None):
        assert version == 3
        return {"name": name, "graph": {"required_secrets": [{"name": "STAGING_HOST"}]}}


class _Catalog:
    async def list_all(self, **_):
        return [CatalogNode(name="open_pull_request", node_type="action", required_secrets=[SecretReq(name="GITHUB_TOKEN")])]


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    for attr, repo in (("provider_repo", _Providers()), ("mcp_server_repo", _Mcp()), ("agent_definition_repo", _Agents()),
                       ("loop_repo", _Loops()), ("catalog_repo", _Catalog())):
        setattr(app.state, attr, repo)
    return TestClient(app)


def test_requirements_aggregate_and_dedupe_by_canonical_name():
    body = _client().get("/secret-requirements").json()
    by_name = {r["name"]: r["declared_by"] for r in body}
    assert [r["name"] for r in body] == sorted(by_name)
    assert {d["kind"] for d in by_name["model_api_key"]} == {"provider", "mcp"}
    assert by_name["model_api_key"][0] == {"kind": "provider", "id": "hosted", "env_key": "MODEL_API_KEY"}


def test_requirements_cover_latest_agent_loop_and_catalog_declarations_only():
    by_name = {r["name"] for r in _client().get("/secret-requirements").json()}
    assert {"ssh_deploy_key", "staging_host", "github_token", "gh_auth"} <= by_name
    assert "old_one" not in by_name


def test_inactive_providers_are_not_requirements():
    body = _client().get("/secret-requirements").json()
    assert not any(d.get("id") == "off" for r in body for d in r["declared_by"])
