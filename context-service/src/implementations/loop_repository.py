import hashlib
import json as _json

import asyncpg

from src.core.graph_structure import validate_structure
from src.core.pin_resolver import (
    MAX_LOOP_NESTING_DEPTH,
    LoopNestingTooDeep,
    RefNotFound,
    top_level_refs,
    try_parse_loop_ref,
    validate_graph_shape,
    validate_ref_grammar,
)
from src.implementations.loop_declared_publish import LoopVersionConflict, publish_loop_row  # noqa: F401  (re-export)

# Content fields hashed for a Loop version's identity. Never id, loop_id,
# version, author or created_at — those are facts about the row, not the
# definition, and hashing them would make every republish of identical
# content mint a fresh identity (migration 044's stated reason for leaving
# these columns default-less).
_CONTENT_FIELDS = ("graph", "params", "outputs", "repeat_config")


class UnknownStateField(Exception):
    """An `.outputs(...)` name, or an edge condition's `other_field`, is not
    a row in the `state_fields` registry.

    Raised at publish, naming every unknown field at once — FR-005 requires
    the operator to state, before starting, what a Loop will produce; an
    output that does not correspond to a real, typed field is not a
    declaration, it is a typo that would only surface later when some other
    Loop tries to consume it. D6's whole point is that two Loops referring
    to the same output name mean the same thing because there is exactly
    one definition of it — accepting an unknown name here would let that
    guarantee quietly not hold.

    Gear 2 design §3, Fork 2 extends the same guarantee to a field-to-field
    predicate's `other_field`: `when_field()` (the SDK) only checks the name
    is non-empty, so an unknown `other_field` published clean and failed
    only later, at run time, inside `evaluate_condition` — after a run had
    already spent real work getting there. `field`, the predicate's other
    side, is deliberately not validated here for either predicate form;
    widening this check to `field` is a different, un-asked-for gate.
    """


class RepeatWithoutOutputs(ValueError):
    """A Loop declares `.repeat()` but no `.outputs()`.

    `.outputs()` governs the cycle boundary (design Fork 5): the declared
    names are exactly what survives into cycle N+1 and everything else
    resets. A repeat loop that declares nothing therefore starts every cycle
    from scratch — it counts iterations while accomplishing nothing, and
    reports healthy cycles the whole way. Refused at publish because that is
    the last point where the author is still in the room.
    """


def _reject_repeat_without_outputs(definition: dict) -> None:
    if not definition.get("repeat_config"):
        return
    if definition.get("outputs"):
        return
    raise RepeatWithoutOutputs(
        f"loop {definition.get('name')!r} declares repeat_config but no outputs — "
        "every cycle would reset its state and converge on nothing"
    )


class PostgresLoopRepository:
    """Loops registry persistence in Postgres."""

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def publish_loop_version(self, definition: dict) -> dict:
        """Publish a Loop version. Identical content returns the existing
        version rather than minting a twin — enforced by the
        UNIQUE (loop_id, content_hash) constraint (migration 046), not by a
        prior SELECT: a SELECT-then-INSERT window let two concurrent
        publishes of identical content both see "no existing row" and both
        insert, which is exactly the twin-version outcome dedupe exists to
        prevent. Concurrent republishing is the expected traffic (a CI loop
        republishing the same Loop every run), not an edge case.

        Five hard gates run before anything is written — each names what
        failed rather than degrading: `graph` must have a shape every
        downstream walker can defend against — edges are a list of pairs or
        dicts, conditions are dicts, `and`/`or` values are lists, `nodes`/
        `phases` entries are refs or `{"ref": str}` (task 4c's
        `validate_graph_shape` — pure structural shape only, not a full
        graph-language schema; runs first so the grammar gate below never
        has to defend itself against a shape it cannot parse), every literal
        ref this graph carries must already be pinned to an exact version
        and every `${slot}` placeholder must name a slot the Loop actually
        declares (Fable ruling #2 — "publish validates grammar, cut
        resolves"; this gate is pure and runs before a connection is even
        acquired), declared outputs and every edge condition's
        `other_field` must already exist in the `state_fields` registry (D6;
        Gear 2 design §3 Fork 2 extends the outputs check to `other_field`),
        and a `loop_ref()`-nested chain may not exceed
        `MAX_LOOP_NESTING_DEPTH` already-published Loops (design's "loops
        nest loops... depth-capped at 3").
        """
        namespace = definition.get("namespace", "local")
        name = definition["name"]
        content_hash = canonical_content_hash(definition)
        await self.check_definition(definition)

        async with self._pool.acquire() as conn:
            loop_id = await self._ensure_loop(conn, namespace, name, definition.get("description", ""))
            row = await publish_loop_row(conn, loop_id, definition, content_hash, _encode)
        decoded = _decode(row)
        # loop_versions carries no name/namespace column (migration 044 — a
        # version's identity is the loop_id FK, not a copy of the Loop's
        # mutable name); the caller and LoopVersion's response_model both
        # need them, so they're attached from the publish call's own inputs
        # rather than re-queried.
        decoded["namespace"] = namespace
        decoded["name"] = name
        return decoded

    async def check_definition(self, definition: dict) -> None:
        """Every publish gate, none of the write. `POST /loops/validate` and
        publish both call this, so the two can never disagree about what a
        valid Loop is (Distributed Monolith)."""
        namespace = definition.get("namespace", "local")
        graph = definition.get("graph") or {}
        validate_graph_shape(graph)
        validate_structure(graph)
        validate_ref_grammar(graph, definition.get("params"))
        _reject_repeat_without_outputs(definition)
        async with self._pool.acquire() as conn:
            await self._validate_outputs(conn, definition.get("outputs") or [])
            await self._validate_other_fields(conn, graph)
            await self._validate_nesting_depth(conn, namespace, definition["name"], definition.get("graph"))

    async def _validate_outputs(self, conn: asyncpg.Connection, outputs: list) -> None:
        if not outputs:
            return
        rows = await conn.fetch(
            "SELECT name FROM state_fields WHERE name = ANY($1) AND is_active = TRUE", list(outputs)
        )
        known = {r["name"] for r in rows}
        unknown = [name for name in outputs if name not in known]
        if unknown:
            raise UnknownStateField(
                f"unknown output field(s) not present in the state_fields registry: {', '.join(unknown)}"
            )

    async def _validate_other_fields(self, conn: asyncpg.Connection, graph: dict) -> None:
        """Mirrors `_validate_outputs`, but the names come from every edge
        condition's `other_field` instead of a flat list — `_collect_other_fields`
        does the tree walk so this method stays a plain registry lookup, same
        shape as the outputs gate it sits beside."""
        other_fields = _collect_other_fields(graph.get("edges") or [])
        if not other_fields:
            return
        rows = await conn.fetch(
            "SELECT name FROM state_fields WHERE name = ANY($1) AND is_active = TRUE", other_fields
        )
        known = {r["name"] for r in rows}
        unknown = sorted({field for field in other_fields if field not in known})
        if unknown:
            raise UnknownStateField(
                f"unknown other_field(s) not present in the state_fields registry: {', '.join(unknown)}"
            )

    async def _validate_nesting_depth(self, conn: asyncpg.Connection, namespace: str, name: str, graph) -> None:
        if not isinstance(graph, dict):
            return
        await _walk_nesting_depth(conn, namespace, top_level_refs(graph), depth=1, chain=(name,))

    async def _ensure_loop(self, conn: asyncpg.Connection, namespace: str, name: str, description: str):
        """Find-or-create the Loop row; a conflict is not a description update
        — description is loop metadata, not version content, and republishing
        content should never silently overwrite it. A single atomic
        upsert — no read-then-write window, matching agent_definition_
        repository's precedent for the same reason."""
        row = await conn.fetchrow(
            """
            INSERT INTO loops (namespace, name, description)
            VALUES ($1, $2, $3)
            ON CONFLICT (namespace, name) DO UPDATE SET updated_at = NOW()
            RETURNING id
            """,
            namespace, name, description,
        )
        return row["id"]

    async def get_loop_version(self, name: str, namespace: str = "local", version: int | None = None):
        """Highest version when version is None — an unpinned ref means latest."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT lv.*, l.name, l.namespace, l.description
                FROM loop_versions lv
                JOIN loops l ON l.id = lv.loop_id
                WHERE l.namespace = $1 AND l.name = $2 AND ($3::int IS NULL OR lv.version = $3)
                ORDER BY lv.version DESC
                LIMIT 1
                """,
                namespace, name, version,
            )
        return _decode(row)

    async def list_loops(self, namespace: str = "local"):
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT l.*, MAX(lv.version) AS latest_version,
                       COALESCE(ARRAY_AGG(lv.version ORDER BY lv.version DESC)
                                FILTER (WHERE lv.version IS NOT NULL), '{}') AS published_versions
                FROM loops l
                LEFT JOIN loop_versions lv ON lv.loop_id = l.id
                WHERE l.namespace = $1
                GROUP BY l.id
                ORDER BY l.name
                """,
                namespace,
            )
        decoded_rows = [dict(r) for r in rows]
        for row in decoded_rows:
            _stringify_uuids(row)
        return decoded_rows


def _collect_other_fields(edges: list) -> list[str]:
    """Every `other_field` named anywhere in this graph's edge conditions.
    Pure — no I/O — so `_validate_other_fields` can tell "nothing to check"
    (empty list, no query) apart from "checked and all known" without ever
    touching the database; and so the nested-condition walk itself is unit-
    testable without a Postgres pool (see TestNoFieldToFieldPredicatesSkips
    TheRegistryQuery).

    `edges` entries are either plain `[source, target]` pairs (no condition,
    the shape older fixtures and unconditional edges use) or
    `{"source", "target", "condition"}` dicts (`_Edge.to_dict()`) — only the
    latter can carry a condition at all.
    """
    fields: list[str] = []
    for edge in edges:
        condition = edge.get("condition") if isinstance(edge, dict) else None
        if condition:
            fields.extend(_other_fields_in_condition(condition))
    return fields


def _other_fields_in_condition(condition) -> list[str]:
    """Depth-first walk of one condition tree: a bare `{"op", "field",
    "other_field"}` predicate, or that predicate wrapped arbitrarily deep in
    `{"and": [...]}` / `{"or": [...]}` combinators (`when()`/`all_of()`/
    `any_of()` in the SDK — see loop.py). A shallow, top-level-only check
    would miss any predicate nested under a combinator, which is worse than
    no check: it would look like coverage while leaving exactly the case the
    design calls out ("nested arbitrarily deep") unvalidated.
    """
    if not isinstance(condition, dict):
        return []
    if "and" in condition:
        return [field for sub in condition["and"] for field in _other_fields_in_condition(sub)]
    if "or" in condition:
        return [field for sub in condition["or"] for field in _other_fields_in_condition(sub)]
    other_field = condition.get("other_field")
    return [other_field] if other_field else []


async def _walk_nesting_depth(conn, namespace: str, refs: list, depth: int, chain: tuple) -> None:
    """Depth-first walk over a graph's loop-kind refs, counting how many
    already-published Loops deep the chain goes. Non-loop refs (agent/
    action/gate) and refs that are not yet in pinned `loop:name@version`
    form (a phase's bare lifecycle name or unresolved `${slot}`) are not
    nesting in the sense this cap governs — `try_parse_loop_ref` returns
    `None` for both and this walk skips them rather than raising; a
    not-yet-pinnable lifecycle ref is a separate, already-documented gap
    (see loop.py's PhaseGraphExpr docstring), not a depth violation.

    No cycle guard here: every ref this walk follows names an
    already-published, immutable Loop version, so a true cycle cannot form
    through legitimate publish ordering (an unpublished version cannot be
    referenced yet, and a published one's own refs were already validated
    against a *smaller* depth when *it* published) — resolve_closure's
    LoopCycleError is the defense-in-depth backstop for a fetch stub that
    does not reflect that invariant (e.g. in tests), not something this
    walk needs to re-implement.
    """
    for ref in refs:
        parsed = try_parse_loop_ref(ref)
        if parsed is None:
            continue
        nested_name, nested_version = parsed
        next_chain = chain + (ref,)
        if depth + 1 > MAX_LOOP_NESTING_DEPTH:
            raise LoopNestingTooDeep(
                f"loop nesting exceeds max depth {MAX_LOOP_NESTING_DEPTH}: {' -> '.join(next_chain)}"
            )
        nested_graph = await _fetch_loop_graph(conn, namespace, nested_name, nested_version)
        await _walk_nesting_depth(conn, namespace, top_level_refs(nested_graph or {}), depth + 1, next_chain)


async def _fetch_loop_graph(conn, namespace: str, name: str, version: int) -> dict | None:
    row = await conn.fetchrow(
        """
        SELECT lv.graph FROM loop_versions lv JOIN loops l ON l.id = lv.loop_id
        WHERE l.namespace = $1 AND l.name = $2 AND lv.version = $3
        """,
        namespace, name, version,
    )
    if row is None:
        raise RefNotFound(f"{name}@{version}")
    graph = row["graph"]
    return _json.loads(graph) if isinstance(graph, str) else graph


def canonical_json(value) -> str:
    """One deterministic JSON serialization: sorted keys, comma-colon
    separators, `ensure_ascii=False`.

    Sanctioned copy of `canonical_json` in
    factory/composition/agent_derivation.py — that module is not importable
    from the deployed context-service image (its Docker build context is
    context-service/, not the repo root). WHAT IS SHARED: only the
    `json.dumps(...)` keyword-argument discipline above (sort_keys,
    separators, ensure_ascii) — that is the one property the pair must never
    drift on, and scripts/tests/test_mirrored_sources_identical.py enforces
    it by AST comparison of exactly those kwargs. WHAT LEGITIMATELY DIFFERS:
    field selection. The factory original filters `_NON_CONTENT_KEYS` out of
    an agent definition before serializing; this copy does no such
    filtering — its callers (`canonical_content_hash` below,
    `pin_repository.closure_content_hash`) do their own field selection
    first. See scripts/gates/mirrored_sources.txt for the full guarantee and
    its residual gap.

    Shared by `canonical_content_hash` below and by
    `pin_repository.closure_content_hash` — a closure is a different shape
    than a Loop version's four content fields, so it cannot reuse
    `canonical_content_hash` itself, but it must use the identical
    serialization discipline.
    """
    return _json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_content_hash(definition: dict) -> str:
    """SHA-256 over the canonical JSON of a Loop version's content fields."""
    content = {field: definition.get(field) for field in _CONTENT_FIELDS}
    return hashlib.sha256(canonical_json(content).encode()).hexdigest()


def _encode(value):
    return None if value is None else _json.dumps(value)


# UUID PRIMARY KEY / FK columns present on loops and loop_versions rows.
# asyncpg returns these as uuid.UUID; LoopVersion/Loop declare id/loop_id as
# str, and pydantic v2 does not coerce UUID into a str field — an
# unstringified value here 500s every route once a typed response_model is
# wired, a failure the repository's own tests cannot see because they never
# cross FastAPI's response-validation path.
_UUID_COLUMNS = ("id", "loop_id")


def _decode(row):
    """asyncpg returns JSONB as str unless a codec is registered; decode here so
    callers never have to know which."""
    if row is None:
        return None
    decoded = dict(row)
    _stringify_uuids(decoded)
    for column in _CONTENT_FIELDS:
        value = decoded.get(column)
        if isinstance(value, str):
            decoded[column] = _json.loads(value)
    return decoded


def _stringify_uuids(decoded: dict) -> None:
    """Mutates in place so both _decode's single-row path and list_loops'
    multi-row path share one conversion rather than each reimplementing it."""
    for column in _UUID_COLUMNS:
        value = decoded.get(column)
        if value is not None:
            decoded[column] = str(value)
