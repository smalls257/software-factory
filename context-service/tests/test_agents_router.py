"""
Tests for the agents router — CRUD logic and the contract it exposes.

FastAPI endpoint responses are exercised via TestClient with a mocked
repository.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.models import UpsertAgentProfileRequest
from src.routers.agents import router  # noqa: F401


# ── The scoring-weight contract is gone (migration 006 dropped the columns) ──


class TestScoringWeightsAreNotPartOfTheContract:
    """A request contract must not carry fields the database cannot store.

    Migration 006_simplify_profiles.sql dropped every w_* and budget_pct_*
    column. The router kept validating them and returned 422 when they did not
    sum to 1.0, so a client could be rejected over a value that had nowhere to
    land and no way to discover it. The fields go, and the validator with them.
    """

    def test_upsert_request_declares_no_weight_fields(self):
        fields = set(UpsertAgentProfileRequest.model_fields)
        fossils = {
            "w_similarity", "w_recency", "w_confidence", "w_frequency", "w_scope",
            "recency_decay_rate", "budget_pct_memories", "budget_pct_graph",
            "budget_pct_conversation",
        }
        assert fields & fossils == set()

    def test_router_exposes_no_weight_validator(self):
        import src.routers.agents as agents_router

        assert not hasattr(agents_router, "_validate_weights")


# ── FastAPI endpoint tests (mocked repository) ────────────────────────────────

def _make_app(repo) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.state.agent_profile_repo = repo
    return app


class MockRepo:
    """In-memory store for agent profiles."""

    def __init__(self, initial=None):
        self._store = {p["role"]: p for p in (initial or [])}

    async def list_agent_profiles(self):
        return list(self._store.values())

    async def get_agent_profile(self, role):
        return self._store.get(role)

    async def upsert_agent_profile(self, role, data):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        self._store[role] = {
            "role": role,
            "created_at": self._store.get(role, {}).get("created_at", now),
            "updated_at": now,
            **data,
        }

    async def delete_agent_profile(self, role):
        self._store.pop(role, None)


SEED_PROFILE = {
    "role": "coder",
    "display_name": "Coder",
    "description": "Writes code",
    # Phase 1 role config fields
    "system_prompt": "",
    "timeout_seconds": 180,
    "is_active": True,
    "trigger_config": {},
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-01-01T00:00:00Z",
}


class TestAgentsEndpoints:
    def _client(self, profiles=None):
        repo = MockRepo([SEED_PROFILE] if profiles is None else profiles)
        app = _make_app(repo)
        return TestClient(app)

    def test_list_returns_all_profiles(self):
        client = self._client()
        res = client.get("/agents")
        assert res.status_code == 200
        data = res.json()
        assert len(data) == 1
        assert data[0]["role"] == "coder"

    def test_list_empty_returns_empty_list(self):
        client = self._client(profiles=[])
        res = client.get("/agents")
        assert res.status_code == 200
        assert res.json() == []

    def test_get_existing_profile(self):
        client = self._client()
        res = client.get("/agents/coder")
        assert res.status_code == 200
        assert res.json()["role"] == "coder"

    def test_get_nonexistent_returns_404(self):
        client = self._client()
        res = client.get("/agents/nonexistent")
        assert res.status_code == 404

    def test_upsert_creates_new_profile(self):
        client = self._client(profiles=[])
        payload = {
            "display_name": "Architect",
            "description": "Designs systems",
        }
        res = client.put("/agents/architect", json=payload)
        assert res.status_code == 200
        assert res.json()["role"] == "architect"
        assert res.json()["display_name"] == "Architect"

    def test_upsert_updates_existing_profile(self):
        client = self._client()
        payload = {**SEED_PROFILE, "display_name": "Updated Coder"}
        payload.pop("role")
        payload.pop("created_at")
        payload.pop("updated_at")
        res = client.put("/agents/coder", json=payload)
        assert res.status_code == 200
        assert res.json()["display_name"] == "Updated Coder"

    def test_delete_existing_returns_204(self):
        client = self._client()
        res = client.delete("/agents/coder")
        assert res.status_code == 204

    def test_delete_nonexistent_returns_404(self):
        client = self._client()
        res = client.delete("/agents/ghost")
        assert res.status_code == 404

    def test_profile_carries_no_model_binding(self):
        # The agents registry owns model/provider binding; the terminal-chat
        # profile keeps only the prompt, so none of those fields may persist
        # or be echoed back.
        repo = MockRepo([])
        client = TestClient(_make_app(repo))
        payload = {"display_name": "Architect", "system_prompt": "Design it."}
        res = client.put("/agents/architect", json={**payload, "model": "x", "provider_id": "y"})
        assert res.status_code == 200
        retired = {"model", "provider_id", "provider", "max_tokens", "allowed_mcp_servers"}
        assert retired.isdisjoint(res.json())
        assert retired.isdisjoint(repo._store["architect"])
        assert res.json()["system_prompt"] == "Design it."


class StubProviders:
    def __init__(self, *rows):
        self._rows = {row["id"]: row for row in rows}

    async def get_provider(self, provider_id):
        return self._rows.get(provider_id)


PROVIDER = {
    "id": "local-model", "display_name": "Local", "agent_provider": "openai", "base_url": "http://models:8081",
    "env_vars": {"PI_PROVIDER": "local"}, "available_models": [{"id": "m1", "context_window": 1000}], "engines": {},
    "is_default": True, "is_active": True, "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
}


class TestRoleModelBinding:
    """Chat agents start from this. Without it they launch with no provider and die at once."""

    def _get(self, profile, *providers):
        app = _make_app(MockRepo([profile]))
        app.state.provider_repo = StubProviders(*providers)
        return TestClient(app).get(f"/agents/{profile['role']}/model-binding")

    def test_returns_the_bound_model_and_provider(self):
        body = self._get({**SEED_PROFILE, "provider_id": "local-model", "model": "m1"}, PROVIDER).json()

        assert body["model"] == "m1"
        assert body["provider"]["id"] == "local-model"
        assert body["provider"]["env_vars"] == {"PI_PROVIDER": "local"}

    def test_an_unbound_role_has_no_provider(self):
        res = self._get({**SEED_PROFILE, "provider_id": None, "model": None})

        assert res.status_code == 200
        assert res.json()["provider"] is None

    def test_a_binding_to_a_missing_provider_is_an_error(self):
        res = self._get({**SEED_PROFILE, "provider_id": "gone", "model": "m1"}, PROVIDER)

        assert res.status_code == 409
        assert "gone" in res.json()["detail"]

    def test_the_profile_itself_still_carries_no_binding(self):
        app = _make_app(MockRepo([{**SEED_PROFILE, "provider_id": "local-model", "model": "m1"}]))

        assert {"provider", "provider_id", "model"} & set(TestClient(app).get("/agents/coder").json()) == set()
