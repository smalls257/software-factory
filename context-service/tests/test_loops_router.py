"""HTTP-level coverage for the loops router.

The repository tests in test_loop_repository.py assert at the repository
level and never cross FastAPI's response-validation path — a response_model
declared with a field type the stored row doesn't actually match (e.g. `id:
str` over a column asyncpg returns as uuid.UUID) is invisible there and only
surfaces as a 500 on a real request. This file exists to catch exactly that
class of gap. Follows test_agent_definition_router.py's harness: runs
against the real repository (the router does nothing but delegate, so a
mocked repo would only prove the mock was wired correctly), rows are
`test-`-prefixed and cleaned up by prefix.
"""
import os
from contextlib import asynccontextmanager

import asyncpg
import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.implementations.loop_repository import PostgresLoopRepository
from src.implementations.pin_repository import PostgresPinRepository
from src.routers.loops import router

DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DB_URL)
    yield p
    await p.close()


@pytest_asyncio.fixture(autouse=True)
async def clean(pool):
    yield
    async with pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM loop_versions WHERE loop_id IN (SELECT id FROM loops WHERE name LIKE 'test-%')"
        )
        await conn.execute("DELETE FROM loops WHERE name LIKE 'test-%'")


@pytest.fixture
def client():
    # The pool must be created inside the app's own lifespan, not in the
    # pytest-asyncio fixture loop: TestClient drives the app from its own
    # portal thread/loop, and an asyncpg pool built on a different loop than
    # the one issuing the query raises "attached to a different loop" (same
    # note as test_agent_definition_router.py).
    @asynccontextmanager
    async def _lifespan(app: FastAPI):
        pool = await asyncpg.create_pool(DB_URL)
        app.state.loop_repo = PostgresLoopRepository(pool)
        app.state.pin_repo = PostgresPinRepository(pool)
        yield
        await pool.close()

    app = FastAPI(lifespan=_lifespan)
    app.include_router(router)
    with TestClient(app) as test_client:
        yield test_client


def _body(**overrides):
    base = {
        "namespace": "local",
        "name": "test-loop",
        "description": "A two-node tracer-bullet loop.",
        "graph": {"nodes": ["coder", "reviewer"], "edges": [["coder", "reviewer"], ["reviewer", "END"]]},
        "params": [{"key": "task", "input_type": "string", "requirement": "required"}],
        # A real state_fields registry row — Task C123 made publish validate
        # outputs against that registry (D6); a made-up name 422s now.
        "outputs": ["branch"],
        "author": "test-author",
    }
    return {**base, **overrides}


def test_post_publishes_a_loop_version_with_a_string_id(client):
    """The regression this test exists to catch: LoopVersion.id/loop_id are
    declared str, but asyncpg returns UUID PRIMARY KEY columns as uuid.UUID.
    Pydantic v2 does not coerce UUID into str, so an unstringified value
    500s here even though every repository-level test passes."""
    res = client.post("/loops", json=_body())

    assert res.status_code == 200
    body = res.json()
    assert isinstance(body["id"], str)
    assert isinstance(body["loop_id"], str)
    assert body["version"] == 1
    assert body["name"] == "test-loop"


def test_get_by_name_returns_the_published_version(client):
    client.post("/loops", json=_body())

    res = client.get("/loops/test-loop")

    assert res.status_code == 200
    body = res.json()
    assert isinstance(body["id"], str)
    assert body["graph"] == {"nodes": ["coder", "reviewer"], "edges": [["coder", "reviewer"], ["reviewer", "END"]]}


def test_get_by_name_404s_for_an_unknown_loop(client):
    res = client.get("/loops/test-no-such-loop")

    assert res.status_code == 404


def test_list_returns_published_loops_with_string_ids(client):
    client.post("/loops", json=_body())

    res = client.get("/loops", params={"namespace": "local"})

    assert res.status_code == 200
    listing = res.json()
    matching = [loop for loop in listing if loop["name"] == "test-loop"]
    assert len(matching) == 1
    assert isinstance(matching[0]["id"], str)


def test_post_with_an_unknown_output_field_422s_naming_it(client):
    """HTTP-level coverage for D6's registry gate — the repository-level
    behavior is test_loop_repository.py's job; this only proves the router
    translates UnknownStateField into a 422 naming the field, matching
    /pins's precedent for a bad-request-against-the-registry's-current-state
    error, rather than letting it surface as a 500."""
    res = client.post("/loops", json=_body(outputs=["not_a_real_field"]))

    assert res.status_code == 422
    assert "not_a_real_field" in res.json()["detail"]


def test_post_with_repeat_but_no_outputs_422s_not_500s(client):
    """Slice 5's RepeatWithoutOutputs is a publish gate exactly like
    UnknownStateField above, so it must reach the client as a 422, not fall
    through the router's except tuple to a 500. The live acceptance found it
    500ing — the gate rejected correctly (no row written) but the HTTP surface
    was a server error, breaking the docstring's own 'all surface as 422s'
    promise. This pins the status so the omission cannot recur."""
    res = client.post("/loops", json=_body(repeat_config={"max_cycles": 3}, outputs=[]))

    assert res.status_code == 422
    assert "outputs" in res.json()["detail"]


def test_post_with_a_bare_literal_lifecycle_ref_422s_naming_it(client):
    """Fable ruling #2, task F1: a phase's lifecycles ref is loop-kind by
    construction — the SDK's PhaseBuilder prefixes it "loop:intake" without
    validating it is pinned. Publish must reject a bare (unversioned) one
    outright, naming the ref and not merely its symptom."""
    res = client.post(
        "/loops",
        json=_body(
            name="test-bare-lifecycle-ref",
            graph={"phases": [{"id": "intake", "lifecycles": [{"ref": "loop:intake"}]}]},
            params=[],
        ),
    )

    assert res.status_code == 422
    assert "loop:intake" in res.json()["detail"]


def test_post_with_a_bare_ref_typed_slot_default_422s_naming_the_slot(client):
    """A `type: "lifecycle_ref"` slot's `default` is an authored ref (rule A
    of the ruling) — `default="localhost_deploy"` (no version) must 422 at
    publish exactly like a literal lifecycle ref would."""
    res = client.post(
        "/loops",
        json=_body(
            name="test-bare-slot-default",
            graph={"phases": [{"id": "develop", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]},
            params=[{"name": "dev_lifecycle", "type": "lifecycle_ref", "default": "localhost_deploy"}],
        ),
    )

    assert res.status_code == 422
    assert "dev_lifecycle" in res.json()["detail"]


def test_post_with_a_slot_placeholder_naming_an_undeclared_slot_422s(client):
    """`${missing_slot}` can never be substituted at cut — there is no
    declared slot to bind or default from — so publish must reject it."""
    res = client.post(
        "/loops",
        json=_body(
            name="test-undeclared-slot",
            graph={"phases": [{"id": "develop", "lifecycles": [{"ref": "${missing_slot}"}]}]},
            params=[],
        ),
    )

    assert res.status_code == 422
    assert "missing_slot" in res.json()["detail"]


def test_post_with_a_pinned_slot_placeholder_and_default_publishes_cleanly(client):
    """The positive case: a `${slot}` placeholder naming a declared slot
    whose default is pinned to an exact version must publish without
    incident — proving the gate rejects only what it should."""
    res = client.post(
        "/loops",
        json=_body(
            name="test-valid-slot-ref",
            graph={"phases": [{"id": "develop", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]},
            params=[{"name": "dev_lifecycle", "type": "lifecycle_ref", "default": "localhost_deploy@1"}],
            outputs=[],
        ),
    )

    assert res.status_code == 200


def test_post_with_an_unknown_other_field_422s_naming_it(client):
    """HTTP-level coverage for the other_field gate (Task 4b, Gear 2 design
    §3 Fork 2) — mirrors test_post_with_an_unknown_output_field_422s_naming_it
    for the field-to-field predicate case."""
    res = client.post(
        "/loops",
        json=_body(
            graph={
                "nodes": ["coder", "reviewer"],
                "edges": [{
                    "source": "coder",
                    "target": "reviewer",
                    "condition": {"op": "eq", "field": "attempt", "other_field": "not_a_real_field"},
                }, {"source": "reviewer", "target": "END"}],
            },
        ),
    )

    assert res.status_code == 422
    assert "not_a_real_field" in res.json()["detail"]


def test_post_with_a_malformed_condition_422s_instead_of_500ing(client):
    """Task 4c's regression case: `_other_fields_in_condition`
    (loop_repository.py) does `for sub in condition["and"]` unguarded — a
    non-list `and` value 500s there today. `validate_graph_shape` must catch
    this before that walker ever runs, surfacing the router's own documented
    contract (every publish rejection is a bad request, not a server
    defect) instead of an unhandled TypeError."""
    res = client.post(
        "/loops",
        json=_body(
            name="test-malformed-condition",
            graph={
                "nodes": ["coder", "reviewer"],
                "edges": [{"source": "coder", "target": "reviewer", "condition": {"and": 5}}],
            },
        ),
    )

    assert res.status_code == 422
    assert "and" in res.json()["detail"]


def test_post_with_an_over_deep_nesting_chain_422s_naming_the_chain(client):
    client.post("/loops", json=_body(name="test-nest-0", graph={"nodes": ["agent:coder@1"], "edges": [["agent:coder@1", "END"]]}))
    client.post("/loops", json=_body(name="test-nest-1", graph={"nodes": ["loop:test-nest-0@1"], "edges": [["loop:test-nest-0@1", "END"]]}))
    client.post("/loops", json=_body(name="test-nest-2", graph={"nodes": ["loop:test-nest-1@1"], "edges": [["loop:test-nest-1@1", "END"]]}))

    res = client.post("/loops", json=_body(name="test-nest-3", graph={"nodes": ["loop:test-nest-2@1"], "edges": [["loop:test-nest-2@1", "END"]]}))

    assert res.status_code == 422
    assert "test-nest-0" in res.json()["detail"]


def test_post_with_a_conflicting_declared_version_409s_naming_it(client):
    client.post("/loops", json=_body(name="test-declared", version=3))

    res = client.post("/loops", json=_body(name="test-declared", version=3, outputs=[]))

    assert res.status_code == 409
    assert "3" in res.json()["detail"]


# ─── Structural gates at publish and validate (WP3-B) ───────────────────────

_OK = {"field": "error", "op": "is_null"}
_FAIL = {"field": "error", "op": "is_not_null"}


def _sound_graph():
    return {
        "entry_node": "coder",
        "nodes": ["coder", "reviewer"],
        "edges": [
            {"source": "coder", "target": "reviewer", "condition": _OK},
            {"source": "coder", "target": "END", "condition": _FAIL},
            {"source": "reviewer", "target": "END"},
        ],
    }


def test_publish_refuses_an_unreachable_node(client):
    graph = {**_sound_graph(), "nodes": ["coder", "reviewer", "island"]}
    graph["edges"] = [*graph["edges"], {"source": "island", "target": "END"}]

    res = client.post("/loops", json=_body(graph=graph))

    assert res.status_code == 422
    assert "unreachable" in res.json()["detail"]


def test_publish_refuses_duplicate_node_ids(client):
    res = client.post("/loops", json=_body(graph={**_sound_graph(), "nodes": ["coder", "coder", "reviewer"]}))

    assert res.status_code == 422
    assert "duplicate" in res.json()["detail"]


def test_publish_accepts_a_sound_graph(client):
    res = client.post("/loops", json=_body(graph=_sound_graph()))
    assert res.status_code == 200, res.text


def _resolvable_graph():
    """The sound graph over refs that cut can resolve (agents seeded by `seeded_agents`)."""
    refs = {"coder": "agent:test-wp3b-coder@1", "reviewer": "agent:test-wp3b-reviewer@1"}
    graph = _sound_graph()
    edges = [{**e, "source": refs[e["source"]], **({"target": refs[e["target"]]} if e["target"] in refs else {})}
             for e in graph["edges"]]
    return {"entry_node": refs["coder"], "nodes": list(refs.values()), "edges": edges}


@pytest_asyncio.fixture
async def seeded_agents(pool):
    async with pool.acquire() as conn:
        for name in ("test-wp3b-coder", "test-wp3b-reviewer"):
            await conn.execute(
                "INSERT INTO agents (name, version, model_binding) VALUES ($1, 1, '{\"model\": \"m\"}')", name
            )
    yield
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM agents WHERE name LIKE 'test-wp3b-%'")


@pytest.mark.usefixtures("seeded_agents")
def test_validate_accepts_an_unpublished_loop_and_writes_nothing(client):
    res = client.post("/loops/validate", json=_body(name="test-validate-only", graph=_resolvable_graph()))

    assert res.status_code == 200
    assert res.json()["node_count"] == 2
    assert len(res.json()["content_hash"]) == 64
    assert client.get("/loops/test-validate-only").status_code == 404


@pytest.mark.usefixtures("seeded_agents")
def test_validate_returns_the_hash_publish_stores(client):
    import asyncio

    body = _body(name="test-validate-hash", graph=_resolvable_graph())
    validated = client.post("/loops/validate", json=body).json()
    assert client.post("/loops", json=body).status_code == 200

    async def _stored_hash():
        conn = await asyncpg.connect(DB_URL)
        try:
            return await conn.fetchval(
                "SELECT lv.content_hash FROM loop_versions lv JOIN loops l ON l.id = lv.loop_id WHERE l.name = $1",
                "test-validate-hash",
            )
        finally:
            await conn.close()

    assert validated["content_hash"] == asyncio.run(_stored_hash())


def test_validate_refuses_a_ref_that_cannot_be_cut(client):
    res = client.post("/loops/validate", json=_body(graph=_resolvable_graph()))

    assert res.status_code == 422
    assert "test-wp3b" in res.json()["detail"]


def test_validate_refuses_what_publish_refuses(client):
    res = client.post("/loops/validate", json=_body(graph={**_sound_graph(), "nodes": ["coder", "coder", "reviewer"]}))

    assert res.status_code == 422
    assert "duplicate" in res.json()["detail"]


def test_list_loops_reports_the_latest_version(client):
    client.post("/loops", json=_body(name="test-versioned", graph=_sound_graph()))
    client.post("/loops", json=_body(name="test-versioned", graph=_sound_graph(), description="v2", params=[]))

    rows = {r["name"]: r for r in client.get("/loops").json()}

    assert rows["test-versioned"]["latest_version"] == 2
    assert rows["test-versioned"]["published_versions"] == [2, 1]


def test_list_loops_reports_null_for_a_loop_with_no_versions(client):
    import asyncio

    async def _insert():
        conn = await asyncpg.connect(DB_URL)
        await conn.execute("INSERT INTO loops (namespace, name) VALUES ('local', 'test-empty-loop')")
        await conn.close()

    asyncio.run(_insert())

    rows = {r["name"]: r for r in client.get("/loops").json()}

    assert rows["test-empty-loop"]["latest_version"] is None
    assert rows["test-empty-loop"]["published_versions"] == []
