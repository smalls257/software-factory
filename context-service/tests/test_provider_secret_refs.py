"""Provider routes store and return `secret://` references only (P1, P2, A1)."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.routers.providers import router

SENTINEL = "sentinel-0123456789abcdef0123456789abcdef"


class FakeProviderRepo:
    def __init__(self, rows: dict[str, dict] | None = None) -> None:
        self.rows = rows or {}

    async def get_provider(self, id):
        return self.rows.get(id)

    async def list_providers(self):
        return list(self.rows.values())

    async def upsert_provider(self, id, data):
        self.rows[id] = _row(id, **{k: v for k, v in data.items() if k != "engines"})

    async def patch_provider(self, id, patch):
        row = self.rows.get(id)
        if row is None:
            return None
        env = {**row["env_vars"], **(patch.get("env_vars") or {})}
        env = {k: v for k, v in env.items() if v is not None}
        self.rows[id] = {**row, **{k: v for k, v in patch.items() if k != "env_vars"}, "env_vars": env}
        return self.rows[id]


def _row(id, env_vars=None, base_url="http://box/v1", engines=None, **extra):
    return {"id": id, "display_name": id, "agent_provider": "hosted_engine", "base_url": base_url,
            "env_vars": env_vars or {}, "available_models": [], "engines": engines or {},
            "is_default": False, "is_active": True, "created_at": None, "updated_at": None, **extra}


def _client(rows=None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.state.provider_repo = FakeProviderRepo(rows)
    return TestClient(app)


def _body(env_vars):
    return {"display_name": "H", "agent_provider": "hosted_engine", "env_vars": env_vars}


def test_put_with_a_literal_key_is_refused_naming_the_key():
    res = _client().put("/providers/hosted", json=_body({"MODEL_API_KEY": SENTINEL}))
    assert res.status_code == 422
    assert "MODEL_API_KEY" in res.text and SENTINEL not in res.text


def test_put_with_a_literal_in_an_engine_block_is_refused():
    body = {**_body({}), "engines": {"pi": {"env_vars": {"MODEL_API_KEY": SENTINEL}, "provider_family": "x"}}}
    res = _client().put("/providers/hosted", json=body)
    assert res.status_code == 422 and SENTINEL not in res.text


def test_put_with_a_ref_is_stored_and_returned_with_secret_refs():
    client = _client()
    res = client.put("/providers/hosted", json=_body({"MODEL_API_KEY": "secret://Model_API_Key"}))
    assert res.status_code == 200
    assert res.json()["env_vars"] == {"MODEL_API_KEY": "secret://Model_API_Key"}
    assert res.json()["secret_refs"] == [{"env_key": "MODEL_API_KEY", "name": "model_api_key"}]


def test_patch_merges_key_by_key_and_keeps_an_existing_ref():
    client = _client({"hosted": _row("hosted", {"MODEL_API_KEY": "secret://model_api_key"})})
    res = client.patch("/providers/hosted", json={"env_vars": {"MODEL_HOST": "h"}})
    assert res.status_code == 200
    assert res.json()["env_vars"] == {"MODEL_API_KEY": "secret://model_api_key", "MODEL_HOST": "h"}


def test_patch_null_deletes_a_key():
    client = _client({"hosted": _row("hosted", {"A": "1", "B": "2"})})
    res = client.patch("/providers/hosted", json={"env_vars": {"A": None}})
    assert res.json()["env_vars"] == {"B": "2"}


def test_patch_with_a_literal_is_refused():
    client = _client({"hosted": _row("hosted")})
    assert client.patch("/providers/hosted", json={"env_vars": {"X_TOKEN": SENTINEL}}).status_code == 422


def test_patch_unknown_provider_is_404():
    assert _client().patch("/providers/nope", json={"is_active": False}).status_code == 404


def test_a_legacy_literal_written_around_the_api_is_never_returned():
    rows = {"old": _row("old", {"MODEL_API_KEY": SENTINEL}, engines={"pi": {"env_vars": {"X_TOKEN": SENTINEL}}})}
    client = _client(rows)
    for res in (client.get("/providers"), client.get("/providers/old")):
        assert SENTINEL not in res.text
    assert client.get("/providers/old").json()["env_vars"]["MODEL_API_KEY"] == "secret://old_model_api_key"


def test_models_for_a_keyed_provider_is_409_naming_the_secret():
    client = _client({"hosted": _row("hosted", {"MODEL_API_KEY": "secret://model_api_key"})})
    res = client.get("/providers/hosted/models")
    assert res.status_code == 409 and "model_api_key" in res.text


def test_refresh_for_a_keyed_provider_is_409():
    client = _client({"hosted": _row("hosted", {"MODEL_API_KEY": "secret://model_api_key"})})
    assert client.post("/providers/hosted/models/refresh").status_code == 409


def test_models_for_a_keyless_provider_still_lists():
    client = _client({"local": _row("local", {"MODEL_API_KEY": "local"})})
    response = AsyncMock()
    response.raise_for_status = lambda: None
    response.json = lambda: {"data": [{"id": "m1"}]}
    with patch("httpx.AsyncClient.get", AsyncMock(return_value=response)) as get:
        res = client.get("/providers/local/models")
    assert res.status_code == 200 and res.json() == ["m1"]
    assert "secret" not in json.dumps(get.call_args.kwargs.get("headers", {}))
