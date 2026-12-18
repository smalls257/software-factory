"""Live-database behavior for cutting pins: idempotency and hash stability.

Follows the per-file pool/clean fixture convention documented in conftest.py
and used by test_loop_repository.py — there is no shared DB-pool fixture in
this package. Rows use a `test-` prefix and clean up in an autouse fixture.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from src.core.pin_resolver import LoopCycleError, LoopNestingTooDeep, UnpinnedBoundValue
from src.implementations.agent_definition_repository import PostgresAgentDefinitionRepository
from src.implementations.loop_repository import PostgresLoopRepository
from src.implementations.pin_provider_snapshot import ProviderNotPinnable
from src.implementations.pin_repository import PostgresPinRepository

DB_URL = os.getenv(
    "TEST_POSTGRES_URL",
    "postgresql://postgres:postgres@localhost:5432/factory_orchestrator",
)
CONTEXT_SERVICE_DIR = Path(__file__).resolve().parents[1]


@pytest_asyncio.fixture
async def pool():
    p = await asyncpg.create_pool(DB_URL)
    yield p
    await p.close()


@pytest_asyncio.fixture(autouse=True)
async def clean(pool):
    yield
    async with pool.acquire() as conn:
        # Prefix-scoped, children first: pins.loop_version_id -> loop_versions
        # -> loops, and agents is independent.
        await conn.execute(
            "DELETE FROM pins WHERE loop_version_id IN "
            "(SELECT lv.id FROM loop_versions lv JOIN loops l ON l.id = lv.loop_id WHERE l.name LIKE 'test-%')"
        )
        await conn.execute(
            "DELETE FROM loop_versions WHERE loop_id IN (SELECT id FROM loops WHERE name LIKE 'test-%')"
        )
        await conn.execute("DELETE FROM loops WHERE name LIKE 'test-%'")
        await conn.execute("DELETE FROM agents WHERE name LIKE 'test-%'")
        await conn.execute("DELETE FROM providers WHERE id LIKE 'test-%'")


@pytest.fixture
def pin_repo(pool):
    return PostgresPinRepository(pool)


@pytest.fixture
def loop_repo(pool):
    return PostgresLoopRepository(pool)


@pytest.fixture
def agent_repo(pool):
    return PostgresAgentDefinitionRepository(pool)


async def _published_loop_version(loop_repo, agent_repo, name="test-loop"):
    """A one-node Loop, published, with its one agent ref already registered
    — the minimum shape resolve_closure needs a real registry read for."""
    await agent_repo.upsert_agent_definition({"name": "test-coder", "version": 1, "model_binding": {"model": "m"}})
    return await loop_repo.publish_loop_version({
        "name": name,
        "graph": {"entry_node": "test-coder", "nodes": ["agent:test-coder@1"], "edges": [["agent:test-coder@1", "END"]]},
    })


@pytest.mark.asyncio
async def test_cutting_the_same_pin_twice_returns_the_same_row(pin_repo, loop_repo, agent_repo):
    loop_version = await _published_loop_version(loop_repo, agent_repo)

    first = await pin_repo.cut_pin(loop_version, "local", {"max_cycles": 3})
    second = await pin_repo.cut_pin(loop_version, "local", {"max_cycles": 3})

    assert first["id"] == second["id"]
    assert first["content_hash"] == second["content_hash"]


@pytest.mark.asyncio
async def test_different_bound_params_cut_different_pins(pin_repo, loop_repo, agent_repo):
    """Re-pinning identical content is idempotent — different content must
    not collapse onto the same row, or bound params would stop mattering."""
    loop_version = await _published_loop_version(loop_repo, agent_repo)

    a = await pin_repo.cut_pin(loop_version, "local", {"max_cycles": 3})
    b = await pin_repo.cut_pin(loop_version, "local", {"max_cycles": 5})

    assert a["id"] != b["id"]
    assert a["content_hash"] != b["content_hash"]


@pytest.mark.asyncio
async def test_a_row_metadata_touch_does_not_change_the_pin(pin_repo, loop_repo, agent_repo, pool):
    """updated_at/is_active are row facts, not content — the closure must not
    hash them, or an unrelated write to the agents row (a re-derivation, an
    admin deactivate/reactivate) would mint a new pin for semantically
    identical content. (Review round 1, Finding 1.)

    Deliberately touches only `updated_at` directly via SQL rather than a
    field the AgentDefinition model treats as content (e.g. description) —
    a description edit legitimately changes the hash under this design, so
    it would not isolate the row-metadata claim this test exists to prove.
    """
    loop_version = await _published_loop_version(loop_repo, agent_repo)
    first = await pin_repo.cut_pin(loop_version, "local", {"max_cycles": 3})

    async with pool.acquire() as conn:
        await conn.execute("UPDATE agents SET updated_at = NOW() WHERE name = 'test-coder'")

    second = await pin_repo.cut_pin(loop_version, "local", {"max_cycles": 3})

    assert second["content_hash"] == first["content_hash"]
    assert second["id"] == first["id"]


@pytest.mark.asyncio
async def test_a_phased_loop_is_pin_cuttable_and_carries_its_nested_loops_leaves(
    pin_repo, loop_repo, agent_repo
):
    """Task C123 closes the gap Phase B recorded in loop.py's own docstring:
    a `loop.phases(...)`-shaped Loop published but was not pin-cuttable.
    Here the outer Loop's phase names an inner Loop
    (`loop:test-inner@1`) as its lifecycle ref — a pinned ref, not the bare
    name/`${slot}` form `standard_sdlc.py` still authors (that form remains
    genuinely un-pin-cuttable; see loop.py's PhaseGraphExpr docstring). The
    inner Loop's own leaf (`test-coder`) must surface inside the cut pin's
    `loop:test-inner` node, in that node's own sub-closure — composition
    core slice 5 stopped flattening a nested loop's leaves into the parent's
    node set, exactly as a `loop_ref()` nested inside `dag()` now also
    retains its nesting rather than flattening.
    """
    inner = await _published_loop_version(loop_repo, agent_repo, name="test-inner")
    outer = await loop_repo.publish_loop_version({
        "name": "test-outer-phased",
        "graph": {
            "phases": [
                {"id": "develop", "lifecycles": [{"ref": f"loop:test-inner@{inner['version']}"}]},
            ]
        },
    })

    pin = await pin_repo.cut_pin(outer, "local", {})

    [inner_node] = pin["closure"]["nodes"]
    assert inner_node["kind"] == "loop"
    nested_leaf_names = [n["name"] for n in inner_node["closure"]["nodes"]]
    assert "test-coder" in nested_leaf_names


def test_canonical_json_agrees_across_the_three_call_sites():
    """Three independently-typed copies of sort_keys/separators/ensure_ascii
    had zero automated protection until this test: factory's original
    (factory/composition/agent_derivation.canonical_json), loop_repository's
    copy (which pin_repository now imports directly rather than holding a
    fourth), and the hash pin_repository actually writes
    (closure_content_hash). A non-ASCII string and an out-of-order nested
    dict distinguish a correct canonicalizer from one that only looks right
    on trivial input. (Review round 1, Finding 2.)
    """
    from factory.composition.agent_derivation import canonical_json as factory_canonical_json
    from src.implementations.loop_repository import canonical_json as loop_canonical_json
    from src.implementations.pin_repository import closure_content_hash

    content = {"z": 1, "a": {"y": 2, "b": "café 日本語 \U0001f600"}}

    factory_out = factory_canonical_json(content)
    loop_out = loop_canonical_json(content)
    assert factory_out == loop_out

    assert closure_content_hash(content) == hashlib.sha256(loop_out.encode()).hexdigest()


_HASH_SNIPPET = """
from src.implementations.pin_repository import closure_content_hash
closure = {
    "loop_version_id": "fixed-id",
    "bound_params": {"max_cycles": 3, "stack": None},
    "entry_node": "test-coder",
    "nodes": [{"id": "test-coder", "kind": "agent", "name": "test-coder", "version": 1, "config": {}}],
    "edges": [],
}
print(closure_content_hash(closure))
"""


async def _published_leaf_loop(loop_repo, agent_repo, name: str, agent_name: str):
    """A one-node Loop over its own dedicated agent, so two of these can be
    told apart by which leaf ends up in a closure."""
    await agent_repo.upsert_agent_definition({"name": agent_name, "version": 1, "model_binding": {"model": "m"}})
    return await loop_repo.publish_loop_version({
        "name": name,
        "graph": {"entry_node": agent_name, "nodes": [f"agent:{agent_name}@1"], "edges": [[f"agent:{agent_name}@1", "END"]]},
    })


async def _published_slotted_loop(loop_repo, agent_repo, name: str, default: str):
    """A phased Loop with one `type: lifecycle_ref` slot — the shape
    `standard_sdlc.py` authors for `dev_lifecycle`. `default` must already be
    pinned ('name@version') to pass publish-time grammar validation (task
    F1's first half); this fixture exists to exercise the SECOND half —
    cut-time substitution — so its own publish must succeed cleanly."""
    await agent_repo.upsert_agent_definition({"name": "test-coder", "version": 1, "model_binding": {"model": "m"}})
    return await loop_repo.publish_loop_version({
        "name": name,
        "graph": {"phases": [{"id": "develop", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]},
        "params": [{"name": "dev_lifecycle", "type": "lifecycle_ref", "default": default}],
    })


@pytest.mark.asyncio
class TestCutTimeSlotSubstitution:
    """Task F1 — cut RESOLVES: the live-DB half of
    test_pin_resolver.py::TestCutTimeSlotSubstitution / ::TestSlotSubstitutionDepthAndCycleBypass.
    Those prove the pure walk; these prove the same behavior survives the
    real transactional cache-warming pass in pin_repository.py, which
    duplicates (and must agree with) resolve_closure's own substitution.
    """

    async def test_a_bare_bound_value_raises_unpinned_bound_value(self, pin_repo, loop_repo, agent_repo):
        loop_version = await _published_slotted_loop(
            loop_repo, agent_repo, "test-slotted-bare-bind", default="localhost_deploy@1"
        )

        with pytest.raises(UnpinnedBoundValue, match="dev_lifecycle"):
            await pin_repo.cut_pin(loop_version, "local", {"dev_lifecycle": "localhost_deploy"})

    async def test_binding_a_loop_into_its_own_slot_raises_loop_cycle_error(self, pin_repo, loop_repo, agent_repo):
        """THE TRAP THE RULING NAMED: bind a Loop's own dev_lifecycle slot to
        itself. Publish succeeds (the slot's default, not the self-binding,
        is what publish-time grammar validation ever saw) — only cutting
        with this bound_params exposes the cycle."""
        loop_version = await _published_slotted_loop(
            loop_repo, agent_repo, "test-self-bound", default="localhost_deploy@1"
        )
        self_ref = f"test-self-bound@{loop_version['version']}"

        with pytest.raises(LoopCycleError, match="test-self-bound"):
            await pin_repo.cut_pin(loop_version, "local", {"dev_lifecycle": self_ref})

    async def test_binding_a_chain_past_depth_three_raises_loop_nesting_too_deep(
        self, pin_repo, loop_repo, agent_repo
    ):
        """Three separately-published Loops, each one's slot DEFAULT naming
        the next — publish validation never saw this chain (each was
        published independently, its own default the only ref publish
        checked), so only cut-time enforcement over the substituted closure
        catches the over-deep nesting."""
        leaf = await _published_leaf_loop(loop_repo, agent_repo, "test-chain-leaf", "test-chain-leaf-agent")
        chain_c = await _published_slotted_loop(
            loop_repo, agent_repo, "test-chain-c", default=f"test-chain-leaf@{leaf['version']}"
        )
        chain_b = await _published_slotted_loop(
            loop_repo, agent_repo, "test-chain-b", default=f"test-chain-c@{chain_c['version']}"
        )
        chain_a = await _published_slotted_loop(
            loop_repo, agent_repo, "test-chain-a", default=f"test-chain-b@{chain_b['version']}"
        )

        with pytest.raises(LoopNestingTooDeep, match="test-chain-b.*test-chain-c.*test-chain-leaf"):
            await pin_repo.cut_pin(chain_a, "local", {})

    async def test_two_cuts_with_different_slot_bindings_hash_differently_and_pull_in_transitive_leaves(
        self, pin_repo, loop_repo, agent_repo
    ):
        """The demonstration that matters most: a closure recording the
        substituted ref without pulling its leaves in would not be a
        closure, and a naive test could pass anyway. Two dedicated inner
        Loops, over two DIFFERENTLY NAMED agents, so which leaf actually
        entered each cut's closure is unambiguous. The nested loop itself
        stays a `kind: "loop"` node (slice 5 stopped flattening it), so the
        leaf that actually entered is read from that node's own
        sub-closure, not the top-level node set."""
        inner_a = await _published_leaf_loop(loop_repo, agent_repo, "test-inner-a", "test-inner-a-agent")
        inner_b = await _published_leaf_loop(loop_repo, agent_repo, "test-inner-b", "test-inner-b-agent")
        outer = await _published_slotted_loop(
            loop_repo, agent_repo, "test-outer-slotted", default=f"test-inner-a@{inner_a['version']}"
        )

        pin_a = await pin_repo.cut_pin(outer, "local", {"dev_lifecycle": f"test-inner-a@{inner_a['version']}"})
        pin_b = await pin_repo.cut_pin(outer, "local", {"dev_lifecycle": f"test-inner-b@{inner_b['version']}"})

        assert pin_a["content_hash"] != pin_b["content_hash"]
        [loop_node_a] = pin_a["closure"]["nodes"]
        [loop_node_b] = pin_b["closure"]["nodes"]
        leaves_a = [n["name"] for n in loop_node_a["closure"]["nodes"]]
        leaves_b = [n["name"] for n in loop_node_b["closure"]["nodes"]]
        assert "test-inner-a-agent" in leaves_a
        assert "test-inner-b-agent" not in leaves_a
        assert "test-inner-b-agent" in leaves_b
        assert "test-inner-a-agent" not in leaves_b


def test_content_hash_is_stable_across_processes():
    """A hash stable only within one process cannot mean identity — Python
    dict ordering makes an in-process comparison weaker than it looks."""
    out = [
        subprocess.run(
            [sys.executable, "-c", _HASH_SNIPPET],
            capture_output=True, text=True, check=True, cwd=CONTEXT_SERVICE_DIR,
        ).stdout
        for _ in range(2)
    ]
    assert out[0] == out[1]
    assert out[0].strip()


@pytest.mark.asyncio
async def test_preview_pin_matches_cut_pin_closure_and_hash_without_writing_row(
    pin_repo, loop_repo, agent_repo, pool,
):
    loop_version = await _published_loop_version(loop_repo, agent_repo, name="test-dry-run-loop")

    preview = await pin_repo.preview_pin(loop_version, "local", {"max_cycles": 3})

    assert preview["id"] == "00000000-0000-0000-0000-000000000000"
    assert preview["dry_run"] is True
    assert preview["namespace"] == "local"
    assert preview["loop"] == {"name": "test-dry-run-loop", "version": loop_version["version"]}
    assert preview["bound_params"] == {"max_cycles": 3}

    async with pool.acquire() as conn:
        count_after_preview = await conn.fetchval(
            "SELECT COUNT(*) FROM pins WHERE loop_version_id = $1", loop_version["id"],
        )
    assert count_after_preview == 0

    persisted = await pin_repo.cut_pin(loop_version, "local", {"max_cycles": 3})
    assert preview["content_hash"] == persisted["content_hash"]
    assert preview["closure"] == persisted["closure"]


async def _two_agent_loop(loop_repo, agent_repo, pool):
    async with pool.acquire() as conn:
        for pid in ("test-prov-a", "test-prov-b"):
            await conn.execute(
                "INSERT INTO providers (id, display_name, agent_provider, env_vars) VALUES ($1, $1, 'fam', '{\"K\": \"1\"}')",
                pid,
            )
    for name, pid in (("test-one", "test-prov-a"), ("test-two", "test-prov-b")):
        await agent_repo.upsert_agent_definition(
            {"name": name, "version": 1, "model_binding": {"provider_id": pid, "model": "m"}}
        )
    return await loop_repo.publish_loop_version({
        "name": "test-two-agents",
        "graph": {"entry_node": "test-one", "nodes": ["agent:test-one@1", "agent:test-two@1"],
                  "edges": [["agent:test-one@1", "agent:test-two@1"], ["agent:test-two@1", "END"]]},
    })


def _provider_ids(pin_row) -> dict:
    closure = pin_row["closure"]
    closure = json.loads(closure) if isinstance(closure, str) else closure
    return {n["name"]: n["config"]["resolved_provider"]["id"] for n in closure["nodes"]}


@pytest.mark.asyncio
async def test_cut_pins_each_agent_to_its_bound_provider(pin_repo, loop_repo, agent_repo, pool):
    loop_version = await _two_agent_loop(loop_repo, agent_repo, pool)
    row = await pin_repo.cut_pin(loop_version, "local", {})
    assert _provider_ids(row) == {"test-one": "test-prov-a", "test-two": "test-prov-b"}


@pytest.mark.asyncio
async def test_provider_edit_after_cut_does_not_change_the_pin(pin_repo, loop_repo, agent_repo, pool):
    loop_version = await _two_agent_loop(loop_repo, agent_repo, pool)
    row = await pin_repo.cut_pin(loop_version, "local", {})
    async with pool.acquire() as conn:
        await conn.execute("UPDATE providers SET base_url = 'http://changed', env_vars = '{}' WHERE id = 'test-prov-b'")
    reread = await pin_repo.get_pin(str(row["id"]))
    assert reread["closure"] == row["closure"]


@pytest.mark.asyncio
async def test_agent_without_provider_id_is_pinned_to_the_default(pin_repo, loop_repo, agent_repo, pool):
    loop_version = await _published_loop_version(loop_repo, agent_repo)
    async with pool.acquire() as conn:
        default_id = await conn.fetchval("SELECT id FROM providers WHERE is_default = TRUE")
    row = await pin_repo.cut_pin(loop_version, "local", {})
    assert _provider_ids(row) == {"test-coder": default_id}


@pytest.mark.asyncio
async def test_agent_bound_to_a_missing_provider_fails_the_cut_naming_both(pin_repo, loop_repo, agent_repo):
    await agent_repo.upsert_agent_definition(
        {"name": "test-coder", "version": 1, "model_binding": {"provider_id": "test-ghost", "model": "m"}}
    )
    loop_version = await loop_repo.publish_loop_version({
        "name": "test-loop", "graph": {"entry_node": "test-coder", "nodes": ["agent:test-coder@1"], "edges": [["agent:test-coder@1", "END"]]},
    })
    with pytest.raises(ProviderNotPinnable, match="test-coder.*test-ghost"):
        await pin_repo.cut_pin(loop_version, "local", {})
