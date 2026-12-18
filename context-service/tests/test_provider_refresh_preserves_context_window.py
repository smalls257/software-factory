"""POST /providers/{id}/models/refresh must not wipe operator-set context_window.

The OpenAI-compatible /v1/models endpoint (what _fetch_live_models queries)
returns only model ids, never context length — some vendors' NATIVE endpoints
do (e.g. LM Studio's /api/v0/models exposes max_context_length), but hardcoding
a vendor's native API shape into context-service would violate the standing
rule that vendor identity lives in registry data, not code. So refresh can only
ever populate ids; any context_window on a model must come from the operator
via the registry, and a refresh must carry it forward rather than resetting it
to unknown.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models import Provider, ProviderModelEntry
from src.routers.providers import router


class FakeProviderRepo:
    def __init__(self, providers: dict[str, dict]) -> None:
        self._rows = providers

    async def get_provider(self, id: str):
        return self._rows.get(id)

    async def upsert_provider(self, id: str, data: dict) -> None:
        self._rows[id] = {**self._rows.get(id, {}), **data, "id": id}


def _row(available_models, base_url="http://box:8089/v1"):
    return {
        "id": "local-llama",
        "display_name": "Local Llama",
        "agent_provider": "openai",
        "base_url": base_url,
        "env_vars": {},
        "available_models": available_models,
        "engines": "{}",
        "is_default": True,
        "is_active": True,
        "created_at": None,
        "updated_at": None,
    }


def _app(repo: FakeProviderRepo) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.state.provider_repo = repo
    return app


def _mock_models_response(ids: list[str]):
    response = AsyncMock()
    response.raise_for_status = lambda: None
    response.json = lambda: {"data": [{"id": i} for i in ids]}
    return response


@pytest.mark.asyncio
async def test_refresh_preserves_context_window_for_known_model_ids():
    repo = FakeProviderRepo({
        "local-llama": _row([{"id": "qwen/qwen3.6-35b-a3b", "context_window": 262144}]),
    })
    app = _app(repo)
    client = TestClient(app)

    mock_client = AsyncMock()
    mock_client.get.return_value = _mock_models_response(["qwen/qwen3.6-35b-a3b"])
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False

    with patch("src.provider_live_models.httpx.AsyncClient", return_value=mock_client):
        resp = client.post("/providers/local-llama/models/refresh")

    assert resp.status_code == 200
    provider = Provider(**resp.json())
    assert provider.available_models == [
        ProviderModelEntry(id="qwen/qwen3.6-35b-a3b", context_window=262144)
    ]


@pytest.mark.asyncio
async def test_refresh_adds_new_model_ids_with_unknown_context_window():
    repo = FakeProviderRepo({"local-llama": _row([])})
    app = _app(repo)
    client = TestClient(app)

    mock_client = AsyncMock()
    mock_client.get.return_value = _mock_models_response(["google/gemma-4-e4b"])
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False

    with patch("src.provider_live_models.httpx.AsyncClient", return_value=mock_client):
        resp = client.post("/providers/local-llama/models/refresh")

    assert resp.status_code == 200
    provider = Provider(**resp.json())
    assert provider.available_models[0].id == "google/gemma-4-e4b"
    assert provider.available_models[0].context_window is None


@pytest.mark.asyncio
async def test_refresh_drops_models_no_longer_reported_live():
    repo = FakeProviderRepo({
        "local-llama": _row([
            {"id": "qwen/qwen3.6-35b-a3b", "context_window": 262144},
            {"id": "retired/old-model", "context_window": 8192},
        ]),
    })
    app = _app(repo)
    client = TestClient(app)

    mock_client = AsyncMock()
    mock_client.get.return_value = _mock_models_response(["qwen/qwen3.6-35b-a3b"])
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False

    with patch("src.provider_live_models.httpx.AsyncClient", return_value=mock_client):
        resp = client.post("/providers/local-llama/models/refresh")

    ids = [m["id"] for m in resp.json()["available_models"]]
    assert ids == ["qwen/qwen3.6-35b-a3b"]
