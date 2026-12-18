"""Round-trip and dedupe behavior for the loops registry.

Publishing is the write path a CI loop republishes through on every run; if
identical content minted a new version each time, the version table would
grow without bound and a Pin's "same content, same identity" guarantee would
be false. This file follows the per-file `pool`/`clean` fixture convention
documented in conftest.py and used by test_agent_definition_repository.py —
there is no shared DB-pool fixture in this package.
"""
import asyncio
import os

import asyncpg
import pytest
import pytest_asyncio

from factory.composition.agent_derivation import canonical_json
from src.core.pin_resolver import LoopNestingTooDeep
from src.implementations.loop_repository import (
    PostgresLoopRepository,
    UnknownStateField,
    _collect_other_fields,
    canonical_content_hash,
)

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
        # Prefix-scoped: this suite runs against the same Postgres the live
        # system uses. Delete versions first — loop_versions.loop_id
        # references loops.id.
        await conn.execute(
            "DELETE FROM loop_versions WHERE loop_id IN (SELECT id FROM loops WHERE name LIKE 'test-%')"
        )
        await conn.execute("DELETE FROM loops WHERE name LIKE 'test-%'")


@pytest.fixture
def repo(pool):
    return PostgresLoopRepository(pool)


def _definition(**overrides):
    base = {
        "namespace": "local",
        "name": "test-loop",
        "description": "A two-node tracer-bullet loop.",
        "graph": {"nodes": ["coder", "reviewer"], "edges": [["coder", "reviewer"], ["reviewer", "END"]]},
        "params": [{"key": "task", "input_type": "string", "requirement": "required"}],
        # "branch"/"pr_url" are real state_fields registry rows — Task C123
        # made publish validate outputs against that registry (D6), so a
        # fixture using a made-up name like the old "report" now 422s.
        "outputs": ["branch"],
        "author": "test-author",
    }
    return {**base, **overrides}


@pytest.mark.asyncio
async def test_publish_then_get_round_trips_content(repo):
    await repo.publish_loop_version(_definition())

    row = await repo.get_loop_version("test-loop")

    assert row["graph"] == {"nodes": ["coder", "reviewer"], "edges": [["coder", "reviewer"], ["reviewer", "END"]]}
    assert row["params"] == [{"key": "task", "input_type": "string", "requirement": "required"}]
    assert row["outputs"] == ["branch"]


@pytest.mark.asyncio
async def test_repeat_config_stays_none_when_absent(repo):
    await repo.publish_loop_version(_definition())

    row = await repo.get_loop_version("test-loop")

    # is None, not falsiness — a NULL repeat_config means "runs once"; an
    # empty dict would mean "repeats with an empty policy" (migration 044).
    assert row["repeat_config"] is None


@pytest.mark.asyncio
async def test_publishing_identical_content_twice_does_not_create_a_second_version(repo):
    first = await repo.publish_loop_version(_definition())
    second = await repo.publish_loop_version(_definition())

    assert first["version"] == second["version"] == 1
    assert first["content_hash"] == second["content_hash"]

    versions = await repo._pool.fetch(
        "SELECT version FROM loop_versions WHERE loop_id = $1", first["loop_id"]
    )
    assert len(versions) == 1


@pytest.mark.asyncio
async def test_publishing_changed_content_creates_version_2(repo):
    await repo.publish_loop_version(_definition())
    changed = await repo.publish_loop_version(_definition(outputs=["branch", "pr_url"]))

    assert changed["version"] == 2

    latest = await repo.get_loop_version("test-loop")
    assert latest["version"] == 2
    assert latest["outputs"] == ["branch", "pr_url"]


@pytest.mark.asyncio
async def test_requesting_an_explicit_version_returns_that_version(repo):
    await repo.publish_loop_version(_definition())
    await repo.publish_loop_version(_definition(outputs=["branch", "pr_url"]))

    first_version = await repo.get_loop_version("test-loop", version=1)

    assert first_version["version"] == 1
    assert first_version["outputs"] == ["branch"]


@pytest.mark.asyncio
async def test_same_name_in_two_namespaces_coexists(repo):
    await repo.publish_loop_version(_definition())
    await repo.publish_loop_version(_definition(namespace="acme"))

    local = await repo.get_loop_version("test-loop", namespace="local")
    acme = await repo.get_loop_version("test-loop", namespace="acme")

    assert local["namespace"] == "local"
    assert acme["namespace"] == "acme"
    assert local["version"] == 1
    assert acme["version"] == 1


@pytest.mark.asyncio
async def test_concurrent_publishes_of_identical_content_yield_exactly_one_version(repo):
    """Sequential calls (the test above) cannot see the READ COMMITTED race:
    two concurrent publishes can both observe "no existing row" and both
    insert, minting two version numbers for one content_hash. This is the
    test that can actually see that — real concurrent DB round trips via
    asyncio.gather, not two calls in sequence on one coroutine."""
    definition = _definition(name="test-loop-concurrent")

    await asyncio.gather(
        repo.publish_loop_version(definition),
        repo.publish_loop_version(definition),
    )

    async with repo._pool.acquire() as conn:
        loop_id = await conn.fetchval(
            "SELECT id FROM loops WHERE namespace = $1 AND name = $2", "local", "test-loop-concurrent"
        )
        versions = await conn.fetch(
            "SELECT version FROM loop_versions WHERE loop_id = $1", loop_id
        )
    assert len(versions) == 1


class TestOutputsValidatedAgainstStateFieldsRegistry:
    """Task C3 / D6: `.outputs(...)` names are refs into `state_fields`, not
    free text — an unknown name is a typo that would only surface later when
    another Loop tries to consume it. Validated here, at publish, in
    context-service (the DSL has no database access)."""

    @pytest.mark.asyncio
    async def test_a_known_state_field_output_publishes_fine(self, repo):
        row = await repo.publish_loop_version(_definition(outputs=["branch", "pr_url"]))
        assert row["outputs"] == ["branch", "pr_url"]

    @pytest.mark.asyncio
    async def test_an_unknown_output_field_raises_naming_it(self, repo):
        with pytest.raises(UnknownStateField, match="not_a_real_field"):
            await repo.publish_loop_version(_definition(outputs=["not_a_real_field"]))

    @pytest.mark.asyncio
    async def test_an_unknown_output_field_does_not_get_published(self, repo):
        """A rejected publish must leave no row behind — a half-written
        Loop version with an invalid output would be worse than no row."""
        with pytest.raises(UnknownStateField):
            await repo.publish_loop_version(_definition(outputs=["not_a_real_field"]))

        row = await repo.get_loop_version("test-loop")
        assert row is None

    @pytest.mark.asyncio
    async def test_no_outputs_declared_publishes_fine(self, repo):
        row = await repo.publish_loop_version(_definition(outputs=[]))
        assert row["outputs"] == []


class TestOtherFieldValidatedAgainstStateFieldsRegistry:
    """Task 4b / Gear 2 design §3 Fork 2: a field-to-field predicate's
    `other_field` is a ref into `state_fields`, exactly as `.outputs()`
    names already are (D6) — the SDK's `when_field()` only checks the name
    is non-empty (no DB access there), so today a typo'd `other_field`
    publishes clean and only fails at run time, deep inside
    `evaluate_condition`, after a run has already spent real work getting
    there. Validated here at publish, walking every edge's condition tree
    (bare, and/or-nested arbitrarily deep) the same way `_validate_outputs`
    walks the flat outputs list.

    `field` (the left-hand side) is deliberately NOT validated here, for
    either predicate form — that asymmetry is what the design asks for;
    widening the check to `field` too is out of this task's scope.
    """

    def _graph_with_condition(self, condition):
        return {
            "nodes": ["coder", "reviewer"],
            "edges": [
                {"source": "coder", "target": "reviewer", "condition": condition},
                {"source": "reviewer", "target": "END"},
            ],
        }

    @pytest.mark.asyncio
    async def test_a_top_level_unknown_other_field_raises_naming_it(self, repo):
        condition = {"op": "eq", "field": "attempt", "other_field": "not_a_real_field"}

        with pytest.raises(UnknownStateField, match="not_a_real_field"):
            await repo.publish_loop_version(_definition(graph=self._graph_with_condition(condition)))

    @pytest.mark.asyncio
    async def test_an_other_field_unknown_field_does_not_get_published(self, repo):
        condition = {"op": "eq", "field": "attempt", "other_field": "not_a_real_field"}

        with pytest.raises(UnknownStateField):
            await repo.publish_loop_version(_definition(graph=self._graph_with_condition(condition)))

        row = await repo.get_loop_version("test-loop")
        assert row is None

    @pytest.mark.asyncio
    async def test_an_other_field_nested_inside_and_or_raises_naming_it(self, repo):
        # Proves the walk is not shallow: the offending other_field is two
        # combinators deep (and -> or -> predicate).
        condition = {
            "and": [
                {"op": "eq", "field": "attempt", "other_field": "branch"},
                {"or": [
                    {"op": "eq", "field": "status", "other_field": "not_a_real_field"},
                ]},
            ]
        }

        with pytest.raises(UnknownStateField, match="not_a_real_field"):
            await repo.publish_loop_version(_definition(graph=self._graph_with_condition(condition)))

    @pytest.mark.asyncio
    async def test_a_known_active_other_field_publishes_fine(self, repo):
        condition = {"op": "eq", "field": "attempt", "other_field": "branch"}

        row = await repo.publish_loop_version(_definition(graph=self._graph_with_condition(condition)))

        assert row["graph"]["edges"][0]["condition"]["other_field"] == "branch"

    @pytest.mark.asyncio
    async def test_ordinary_field_op_literal_conditions_are_unaffected(self, repo):
        condition = {"op": "eq", "field": "status", "value": "done"}

        row = await repo.publish_loop_version(_definition(graph=self._graph_with_condition(condition)))

        assert row["version"] == 1

    @pytest.mark.asyncio
    async def test_a_graph_with_no_edges_publishes_fine(self, repo):
        row = await repo.publish_loop_version(_definition(graph={"nodes": ["coder"], "edges": [["coder", "END"]]}))

        assert row["version"] == 1


class TestNoFieldToFieldPredicatesSkipsTheRegistryQuery:
    """Absent and empty are different facts: a graph with no field-to-field
    predicates at all must not issue a registry query, and certainly must
    not be rejected. Exercised directly against the pure collector and the
    validation method with a conn stub that raises if `fetch` is ever
    called — proving the early return, not just its visible symptom (a
    successful publish would also pass if the query silently no-opped)."""

    def test_collect_other_fields_returns_empty_for_a_plain_edge_list(self):
        graph = {"nodes": ["coder", "reviewer"], "edges": [["coder", "reviewer"], ["reviewer", "END"]]}
        assert _collect_other_fields(graph.get("edges") or []) == []

    def test_collect_other_fields_returns_empty_when_no_condition_present(self):
        edges = [{"source": "coder", "target": "reviewer"}]
        assert _collect_other_fields(edges) == []

    @pytest.mark.asyncio
    async def test_validate_other_fields_does_not_query_when_none_are_present(self, repo):
        class _ExplodingConn:
            async def fetch(self, *args, **kwargs):
                raise AssertionError("registry queried with no other_field present")

        graph = {"nodes": ["coder", "reviewer"], "edges": [["coder", "reviewer"], ["reviewer", "END"]]}
        await repo._validate_other_fields(_ExplodingConn(), graph)  # must not raise


class TestLoopNestingDepthCap:
    """Task C1 / design D5: "loops nest loops... depth-capped at 3." A
    `loop_ref()`-nested chain of already-published Loops may not exceed that
    depth — enforced as a hard error at publish, naming the chain. The cap
    necessarily fires at the moment the over-deep link itself is published
    (walking from *that* Loop as root, depth 1): a Loop whose own nesting is
    already 4 deep should never have become publishable, so there is no
    separate "wrapper" step — test-nest-3 below IS the depth-4 violation.
    """

    async def _publish_three_deep_chain(self, repo) -> None:
        """test-nest-2 -> test-nest-1 -> test-nest-0 -> agent:coder@1: 3 loop
        levels, exactly at the cap — the deepest chain that must still
        publish successfully."""
        await repo.publish_loop_version(_definition(
            name="test-nest-0",
            graph={"nodes": ["agent:coder@1"], "edges": [["agent:coder@1", "END"]]},
            outputs=[],
        ))
        await repo.publish_loop_version(_definition(
            name="test-nest-1",
            graph={"nodes": ["loop:test-nest-0@1"], "edges": [["loop:test-nest-0@1", "END"]]},
            outputs=[],
        ))
        await repo.publish_loop_version(_definition(
            name="test-nest-2",
            graph={"nodes": ["loop:test-nest-1@1"], "edges": [["loop:test-nest-1@1", "END"]]},
            outputs=[],
        ))

    @pytest.mark.asyncio
    async def test_a_three_deep_nesting_chain_publishes_fine(self, repo):
        await self._publish_three_deep_chain(repo)
        # No raise is the assertion; also confirm the top link actually landed.
        row = await repo.get_loop_version("test-nest-2")
        assert row["version"] == 1

    @pytest.mark.asyncio
    async def test_a_four_deep_nesting_chain_raises_naming_the_chain(self, repo):
        await self._publish_three_deep_chain(repo)

        with pytest.raises(LoopNestingTooDeep, match="test-nest-0"):
            await repo.publish_loop_version(_definition(
                name="test-nest-3",
                graph={"nodes": ["loop:test-nest-2@1"], "edges": [["loop:test-nest-2@1", "END"]]},
                outputs=[],
            ))

    @pytest.mark.asyncio
    async def test_an_over_deep_chain_does_not_get_published(self, repo):
        await self._publish_three_deep_chain(repo)

        with pytest.raises(LoopNestingTooDeep):
            await repo.publish_loop_version(_definition(
                name="test-nest-3",
                graph={"nodes": ["loop:test-nest-2@1"], "edges": [["loop:test-nest-2@1", "END"]]},
                outputs=[],
            ))

        row = await repo.get_loop_version("test-nest-3")
        assert row is None


def test_canonical_content_hash_agrees_with_slice_2s_canonical_json():
    """The one defect this slice cannot afford is two canonicalizations that
    quietly disagree — that would make a Pin's content_hash stop meaning
    identity. This pins the copy in loop_repository.py against the original
    in factory/composition/agent_derivation.py on a fixed input, including a
    non-ASCII string — without it, this test cannot distinguish
    ensure_ascii=False from the (different) default on either side."""
    content = {
        "graph": {"nodes": ["coder", "reviewer"], "edges": [["coder", "reviewer"], ["reviewer", "END"]]},
        "params": [{"key": "task", "input_type": "string", "requirement": "required"}],
        "outputs": ["report", "résumé 概要"],
        "repeat_config": None,
    }

    # canonical_json takes a full definition and excludes row-fact keys;
    # none of the four content fields are in its exclusion set, so passing
    # only content fields is a faithful comparison of the two functions'
    # serialization discipline, not just their inputs.
    expected_canonical = canonical_json(content)

    definition = {**content, "id": "row-id", "created_at": "now", "author": "someone"}
    actual_hash = canonical_content_hash(definition)

    import hashlib
    assert actual_hash == hashlib.sha256(expected_canonical.encode()).hexdigest()


@pytest.mark.asyncio
async def test_publish_rejects_repeat_without_declared_outputs(repo):
    """A repeat loop with no declared outputs resets its state every cycle:
    it converges on nothing while reporting healthy cycles."""
    definition = {
        "name": "no_outputs",
        "graph": {"nodes": ["agent:coder@1"], "edges": [["agent:coder@1", "END"]]},
        "repeat_config": {"max_cycles": 3},
        "outputs": [],
    }

    from src.implementations.loop_repository import RepeatWithoutOutputs
    with pytest.raises(RepeatWithoutOutputs) as excinfo:
        await repo.publish_loop_version(definition)

    assert "no_outputs" in str(excinfo.value)


@pytest.mark.asyncio
async def test_publish_allows_a_single_pass_loop_with_no_outputs(repo):
    """No repeat_config means "runs once" — there is no boundary for state to
    cross, so declaring nothing is correct, not an omission."""
    definition = {
        "name": "test-single-pass",
        "graph": {"nodes": ["agent:coder@1"], "edges": [["agent:coder@1", "END"]]},
        "outputs": [],
    }

    published = await repo.publish_loop_version(definition)

    assert published["version"] == 1
