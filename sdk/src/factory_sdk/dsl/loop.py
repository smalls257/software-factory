"""`@loop` — the DSL for composition-core slice 3.

Phase A proved a two-node loop could be authored and compiled through
today's untouched runtime: no slots, no nesting, no phases, no `.repeat()`.
Phase B (composition-core slice 3, task B — the `@loop_template` fold-in)
adds `loop.phases(...)`: an author writing what used to be a
`@loop_template` now returns `loop.phases(...)` instead of `loop.dag(...)`
from the same `@loop`-decorated function. True loop-nesting, `.repeat()` as
a chain method, and `.outputs()` validation against `state_fields` are
still Phase C, deliberately not invented here — see `loop.phases()`'s
docstring for exactly what did and did not fold in.

This module (and `phase.py`, `expr.py`, `phase_names.py`, `phase_signals.py`
— the rest of this `dsl` package) produces dicts only — no httpx, no Temporal, no Redis, no asyncpg. HTTP
lives one level up, in `publish.py` / `client.py` / `cli.py`. This is the
"DSL half" vs. "loader/runner half" seam `factory/internal_sdk/AGENTS.md`
already documented; composition-core slice 3 task B's job was to give it
somewhere pip-installable to live. `dsl/test_no_runtime_dependencies.py`
(sdk/tests/dsl/) enforces the seam by walking every module in this
directory for a forbidden import.

Validation happens at build time (in the REPL), not at publish or on the
server — the three checks below mirror `factory/internal_sdk/graph_builder.py`,
which exists for the same reason: catch authoring mistakes before any round
trip.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .phase import PhaseBuilder, SlotBuilder


# The runtime's terminal convention (factory/pipeline/graph.py's `resolve_next`,
# mirrored by factory/internal_sdk/graph_builder.py's `_END`): a node completes
# the pipeline only by way of an *explicit* edge whose target is this sentinel.
# A node with zero outbound edges is not "implicitly terminal" — the Temporal
# workflow calls `resolve_next` on every node it runs and raises
# "No outbound edge resolved" the moment that call finds nothing to match,
# terminal or not. Confirmed against `blueprint_edges` for a live blueprint
# (`autonomous_coder_python`): its terminal nodes (`auto_merge`, `human_gate`)
# carry rows with `target = 'END'`, not an absence of rows.
_END = "END"


@dataclass(frozen=True)
class NodeRef:
    """A typed reference to a catalog entry: an agent, action, or gate at an
    exact version. `id` is "kind:name@version" — context-service's
    `pin_resolver.parse_ref` grammar (`_REF_PATTERN`), not a private format
    of this module's own invention. The graph this builds is walked by that
    resolver verbatim, so the two must agree on what a ref looks like.

    `params` (composition-core slice 3, task F3) is the per-node params
    channel `dag()`/`build_graph()` used to lack entirely — the gap task F2
    disclosed rather than papered over when `factory/lifecycles/
    localhost_deploy.py` lost its LOCALHOST_* env params converting from
    `@lifecycle` to `@loop`. Content, not row metadata (the pin's
    `_curate_config` distinction): it is part of what THIS node *is*, so it
    rides in `GraphExpr.to_dict()`'s "nodes" entry and therefore into the
    closure and `content_hash` — two loops differing only in one node's
    params are different loops. Empty by default (`{}`, never `None`) so a
    node with no authored params round-trips as a bare ref string, byte-for-
    byte what every existing published Loop already emits.
    """
    kind: str
    name: str
    version: str
    params: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        return f"{self.kind}:{self.name}@{self.version}"


def _node_ref(kind: str, ref: str, params: dict | None = None) -> NodeRef:
    name, _, version = ref.partition("@")
    if not name or not version:
        raise ValueError(f"{kind} ref '{ref}' must be 'name@version'")
    return NodeRef(kind=kind, name=name, version=version, params=dict(params or {}))


def agent(ref: str, params: dict | None = None) -> NodeRef:
    return _node_ref("agent", ref, params)


def action(ref: str, params: dict | None = None) -> NodeRef:
    return _node_ref("action", ref, params)


def gate(ref: str, params: dict | None = None) -> NodeRef:
    return _node_ref("gate", ref, params)


def _node_dict(node: NodeRef) -> str | dict:
    """A node's wire form: its bare ref string, or `{"ref", "params"}` when it
    carries authored params. See `GraphExpr.to_dict`'s comment for why the
    bare-string form must survive untouched for every node that declares
    none.
    """
    if not node.params:
        return node.id
    return {"ref": node.id, "params": node.params}


def loop_ref(ref: str) -> NodeRef:
    """Nest another, already-published Loop as a node inside `dag()` (design
    D5 — "loops nest loops; agents, actions and skills are leaves"). Produces
    a `kind="loop"` NodeRef, walked exactly like an agent/action/gate leaf by
    `dag()`/`build_graph()` — the DSL does not distinguish node kinds when
    assembling edges — but recursed into (not treated as a leaf) by
    `pin_resolver._walk_refs` on the context-service side, and depth- and
    cycle-checked there too: this module has no I/O, so it cannot see what a
    referenced Loop version actually contains, and the version being ref'd
    must already be published (a pin is over exact versions, never "latest",
    so `ref` is 'name@version' like every other node kind here). The depth
    cap (3) and cycle rejection are enforced at publish/resolve time in
    context-service, not here.
    """
    return _node_ref("loop", ref)


# The operator set `factory.condition_evaluator.evaluate_condition` actually
# implements (its `_evaluate_field` match statement) — not the shorter list
# in the composition-core design note, which is illustrative rather than
# exhaustive. `contains`/`not_contains`/`is_empty`/`is_not_empty` are real
# and included; there is no field-to-field compare (the evaluator only ever
# reads a literal via `condition.get("value")`), so that form is not offered
# here — offering it would let an author write a predicate this runtime
# cannot evaluate.
_SUPPORTED_OPS = frozenset(
    {
        "eq", "neq", "gt", "gte", "lt", "lte",
        "is_null", "is_not_null",
        "contains", "not_contains",
        "is_empty", "is_not_empty",
    }
)
_OPS_WITHOUT_VALUE = frozenset({"is_null", "is_not_null", "is_empty", "is_not_empty"})
_NO_VALUE = object()

_ERROR_FIELD = "error"


@dataclass(frozen=True)
class Predicate:
    """A validated field-op-literal condition, or an `and`/`or` composition of
    them — the exact dict shape `evaluate_condition` reads (confirmed against
    `blueprint_edges` in the live database and against
    `factory/condition_evaluator.py`). Built only through `when`/`all_of`/
    `any_of`, never by hand, so a predicate this object holds is always one
    the runtime can execute — no lambdas, no callables, nothing the evaluator
    would silently fail to recognise.
    """

    condition: dict

    def to_dict(self) -> dict:
        return self.condition


# `{"always": true}` is still a legal condition per evaluate_condition — used
# explicitly (never as a silent default) when an author wants an edge to fire
# unconditionally, e.g. a dedicated error-handling node's own path to END.
ALWAYS = Predicate({"always": True})


def when(field: str, op: str, value: Any = _NO_VALUE) -> Predicate:
    """Build a single field-op[-value] predicate. Raises at authoring time,
    naming the operator, if `op` is not one `evaluate_condition` implements —
    the alternative is a routing edge that quietly falls back to
    `{"always": true}` inside a live pipeline run, which is the exact bug
    this DSL exists to close, reintroduced as a "typo in an operator name."
    """
    if op not in _SUPPORTED_OPS:
        raise ValueError(
            f"unsupported operator '{op}' for field '{field}' — "
            f"the runtime's evaluate_condition implements {sorted(_SUPPORTED_OPS)}"
        )
    if op in _OPS_WITHOUT_VALUE:
        return _predicate_without_value(field, op, value)
    return _predicate_with_value(field, op, value)


def _reject_right_hand_side(field: str, op: str) -> None:
    """Both `when()` and `when_field()` route rejection of a right-hand side
    through here so the two entry points cannot drift into two different
    wordings for the same failure — an operator in `_OPS_WITHOUT_VALUE` takes
    no right-hand side regardless of whether the caller offered a literal or
    a field name, so there is only one message to maintain.
    """
    raise ValueError(
        f"operator '{op}' on field '{field}' does not take a right-hand side "
        f"— use when('{field}', '{op}')"
    )


def _predicate_without_value(field: str, op: str, value: Any) -> Predicate:
    if value is not _NO_VALUE:
        _reject_right_hand_side(field, op)
    return Predicate({"op": op, "field": field})


def _predicate_with_value(field: str, op: str, value: Any) -> Predicate:
    if value is _NO_VALUE:
        raise ValueError(f"operator '{op}' on field '{field}' requires a value")
    return Predicate({"op": op, "field": field, "value": value})


def when_field(field: str, op: str, other_field: str) -> Predicate:
    """Build a field-to-field predicate: `when_field("attempt", "gt", "max_attempts")`.

    Rejects at authoring time the same way `when()` does. An operator in
    `_OPS_WITHOUT_VALUE` has no right-hand side, so a two-field form of it
    cannot mean anything -- allowing it would author an edge whose condition
    the evaluator silently reads as a literal comparison against None.
    """
    if op not in _SUPPORTED_OPS:
        raise ValueError(
            f"unsupported operator '{op}' for field '{field}' — "
            f"the runtime's evaluate_condition implements {sorted(_SUPPORTED_OPS)}"
        )
    if op in _OPS_WITHOUT_VALUE:
        _reject_right_hand_side(field, op)
    if not other_field or not other_field.strip():
        raise ValueError(f"other_field for field '{field}' must be a non-empty state field name")
    return Predicate({"op": op, "field": field, "other_field": other_field})


def all_of(*predicates: Predicate) -> Predicate:
    """`{"and": [...]}` — every predicate must hold."""
    _reject_too_few(predicates, "all_of")
    return Predicate({"and": [p.condition for p in predicates]})


def any_of(*predicates: Predicate) -> Predicate:
    """`{"or": [...]}` — any predicate holding is enough."""
    _reject_too_few(predicates, "any_of")
    return Predicate({"or": [p.condition for p in predicates]})


def _reject_too_few(predicates: tuple[Predicate, ...], fn_name: str) -> None:
    if len(predicates) < 2:
        raise ValueError(f"{fn_name}() requires at least two predicates")


@dataclass(frozen=True)
class _Edge:
    source: str
    target: str
    # None means "no condition authored" — build_graph()'s own callers (the
    # low-level TestGraphValidation-style usage) still get a plain edge dict;
    # _edge_from_resolved in the Temporal workflow defaults an absent
    # "condition" key to {"always": true} itself. dag() never leaves this
    # None — see its docstring for why "always true" is the bug, not a
    # legitimate default.
    condition: dict | None = None

    def to_dict(self) -> dict:
        payload = {"source": self.source, "target": self.target}
        if self.condition is not None:
            payload["condition"] = self.condition
        return payload


@dataclass(frozen=True)
class GraphExpr:
    """The graph half of a Loop — what a `@loop`-decorated function returns."""
    entry_node: str
    nodes: tuple[NodeRef, ...]
    edges: tuple[_Edge, ...]
    # Set only via `.repeat(...)`; absent (None) means "runs once", never `{}`
    # — migration 044's loop_versions.repeat_config column has no default for
    # exactly this reason (see LoopDefinition.repeat_config).
    repeat_config: dict | None = None
    # Set only via `.outputs(...)`. Field is named `output_names`, not
    # `outputs`, because a dataclass field and a method cannot share a name —
    # `.outputs(...)` below is the public chain method authors call.
    output_names: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        # "nodes" entries are ref strings by default -- pin_resolver.resolve_closure
        # (context-service) walks graph["nodes"] expecting "kind:name@version" strings
        # it can hand to parse_ref, and stores a leaf's *bare* name as closure id/name,
        # never the ref itself. A node carrying authored params (task F3) is the one
        # exception: it serializes as {"ref": <id>, "params": {...}} instead of the
        # bare string, and pin_resolver.top_level_refs/_dag_node_params on the other
        # side unpack that shape back to the same ref grammar -- a params-free node
        # (every node published before this task) round-trips byte-for-byte unchanged.
        return {
            "entry_node": self.entry_node,
            "nodes": [_node_dict(n) for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
        }

    def repeat(self, *, max_cycles: int | str | None = None, convergence: dict | None = None) -> "GraphExpr":
        """Chain method: `loop.dag(...).repeat(max_cycles=5)`. Populates
        `repeat_config`; never called means it stays `None`, not `{}` — see
        the field's own comment for why that distinction is load-bearing.
        `max_cycles` accepts a `${slot}` placeholder string, matching the
        syntax already live in `loop_template_versions.cycle_config`
        (`factory/loop_templates/standard_sdlc.py`'s
        `repeat_config={"max_cycles": "${max_cycles}"}`) rather than
        inventing a second one.
        """
        return dataclasses.replace(self, repeat_config=_repeat_config_dict(max_cycles, convergence))

    def outputs(self, *names: str) -> "GraphExpr":
        """Chain method: `loop.dag(...).outputs("branch", "pr_url")`. Each
        name is validated against the `state_fields` registry at PUBLISH
        time in context-service, not here — this module has no database
        access (Buffer: the DSL half stays infra-free), so the earliest this
        code can check anything is that the names are non-empty strings.
        """
        _reject_blank_names(names)
        return dataclasses.replace(self, output_names=names)


# An edge spec is either a bare (source, target) pair — condition omitted,
# runtime defaults it to {"always": true} — or (source, target, Predicate)
# when the author needs the edge gated. Only a Predicate is accepted in the
# third slot: Predicate is built exclusively by when()/all_of()/any_of(),
# which reject unsupported operators before a dict this shape ever exists.
EdgeSpec = tuple[str, str] | tuple[str, str, Predicate]


def _repeat_config_dict(max_cycles: int | str | None, convergence: dict | None) -> dict:
    if max_cycles is None and convergence is None:
        raise ValueError("repeat() requires at least one of max_cycles or convergence")
    config: dict[str, Any] = {}
    if max_cycles is not None:
        config["max_cycles"] = max_cycles
    if convergence is not None:
        config["convergence"] = convergence
    return config


def _reject_blank_names(names: tuple[str, ...]) -> None:
    if not names:
        raise ValueError("outputs() requires at least one field name")
    for n in names:
        if not isinstance(n, str) or not n.strip():
            raise ValueError(f"outputs() field names must be non-empty strings; got {n!r}")


def build_graph(
    *,
    entry: str,
    nodes: Iterable[NodeRef],
    edges: Iterable[EdgeSpec],
) -> GraphExpr:
    """Validate and assemble a graph. Raises naming the offending node or edge —
    the same three checks as `graph_builder.build()`: duplicate ids, a missing
    entry, and dangling edges.
    """
    node_list = list(nodes)
    _reject_duplicate_node_ids(node_list)
    _reject_missing_entry(entry, node_list)

    edge_list = [_edge_from_spec(spec) for spec in edges]
    _reject_dangling_edges(edge_list, node_list)
    _reject_nodes_with_no_outbound_path(edge_list, node_list)

    return GraphExpr(entry_node=entry, nodes=tuple(node_list), edges=tuple(edge_list))


def _edge_from_spec(spec: EdgeSpec) -> _Edge:
    if len(spec) == 2:
        source, target = spec
        return _Edge(source=source, target=target)
    source, target, predicate = spec
    return _Edge(source=source, target=target, condition=predicate.to_dict())


def _reject_duplicate_node_ids(nodes: list[NodeRef]) -> None:
    seen: set[str] = set()
    for n in nodes:
        if n.id in seen:
            raise ValueError(f"duplicate node id '{n.id}' — each id must be unique")
        seen.add(n.id)


def _reject_missing_entry(entry: str, nodes: list[NodeRef]) -> None:
    if entry not in {n.id for n in nodes}:
        raise ValueError(f"entry node '{entry}' not in nodes")


def _reject_dangling_edges(edges: list[_Edge], nodes: list[NodeRef]) -> None:
    valid_ids = {n.id for n in nodes}
    for edge in edges:
        if edge.source not in valid_ids:
            raise ValueError(f"edge source '{edge.source}' is not a declared node")
        if edge.target not in valid_ids and edge.target != _END:
            raise ValueError(f"edge target '{edge.target}' is not a declared node or {_END}")


def _reject_nodes_with_no_outbound_path(edges: list[_Edge], nodes: list[NodeRef]) -> None:
    """A node with no outbound edge is not implicitly terminal (see `_END`
    docstring above) — it is a graph the runtime cannot finish walking. Catch
    that here, at authoring time, naming the stranded node, rather than let it
    surface as a Temporal crash loop after the node's expensive work is done.
    """
    sources_with_outbound = {e.source for e in edges}
    for n in nodes:
        if n.id not in sources_with_outbound:
            raise ValueError(
                f"node '{n.id}' has no outbound edge and is not terminal — "
                f"add an edge to {_END}"
            )


def dag(*nodes: NodeRef, on_error: NodeRef | str | None = None) -> GraphExpr:
    """Chain node refs sequentially: entry is the first node, and every edge —
    including the last node's edge to `_END` — fires only when
    `{"op": "is_null", "field": "error"}` holds, gating on the *source*
    node's own outcome rather than the naive {"always": true} `loop.dag()`
    used to emit. That default is what let a live run open a pull request
    while the coder node had failed `RoleOutputInvalid` on every attempt:
    every edge fired regardless of state, so a broken node's failure never
    stopped the next node from running on top of it.

    The terminal edge gets the same gate, not an unconditional one: a last
    node that fails its own validation should not be able to report the
    loop "complete" either, for the same reason a middle node shouldn't be
    allowed to hand broken state downstream. With no `on_error`, a failing
    last node has no edge that fires and the Temporal workflow raises "No
    outbound edge resolved" — the loop halts loudly rather than completing
    on a lie.

    `on_error` is how an author routes `error is not null` explicitly
    instead of accepting that halt: a `NodeRef` (appended to the graph if
    not already one of `nodes`, and given its own unconditional edge to
    `_END` so it always terminates the loop) or the literal string "END" to
    stop immediately without further work. Every node in the chain — not
    just the last — gets the failure edge, since any of them can be the one
    that errors.
    """
    if not nodes:
        raise ValueError("loop.dag() requires at least one node")

    graph_nodes, error_target = _resolve_error_target(nodes, on_error)
    edges = _sequential_edges(nodes, error_target)
    if isinstance(on_error, NodeRef) and on_error not in nodes:
        edges.append((on_error.id, _END, ALWAYS))

    return build_graph(entry=nodes[0].id, nodes=graph_nodes, edges=edges)


def _resolve_error_target(
    nodes: tuple[NodeRef, ...], on_error: NodeRef | str | None
) -> tuple[list[NodeRef], str | None]:
    graph_nodes = list(nodes)
    if isinstance(on_error, NodeRef):
        if on_error not in nodes:
            graph_nodes.append(on_error)
        return graph_nodes, on_error.id
    return graph_nodes, on_error


def _sequential_edges(
    nodes: tuple[NodeRef, ...], error_target: str | None
) -> list[EdgeSpec]:
    edges: list[EdgeSpec] = []
    for i, node in enumerate(nodes):
        success_target = nodes[i + 1].id if i + 1 < len(nodes) else _END
        edges.append((node.id, success_target, when(_ERROR_FIELD, "is_null")))
        if error_target is not None:
            edges.append((node.id, error_target, when(_ERROR_FIELD, "is_not_null")))
    return edges


@dataclass(frozen=True)
class PhaseGraphExpr:
    """The graph half of a phased/repeating Loop — what `loop.phases(...)`
    returns, the `@loop_template` fold-in counterpart to `GraphExpr`.

    Where this DISAGREES with `dag()`'s graph model (recorded per the task
    brief — the existing `@loop` wins in every case below):

    * `dag()`'s nodes are catalog leaf refs (`kind:name@version`) walked by
      context-service's `pin_resolver` into a pin closure today. A phase's
      `lifecycles=[...]` refs a whole sub-graph, not a leaf. Task C2 taught
      `pin_resolver.resolve_closure` to walk `graph["phases"]` too, so a
      phased Loop IS now pin-cuttable — but only for phases whose
      `lifecycles` are pinned `"loop:name@version"` refs. `standard_sdlc.py`
      (this module's own live consumer) still authors bare names and
      `${slot}` placeholders (`lifecycles=["intake"]`,
      `lifecycles=["${dev_lifecycle}"]`) — those are not pin-cuttable yet
      (closure resolution raises `RefNotFound`, naming the malformed ref,
      rather than silently dropping them), because `PhaseBuilder` has no
      pinning story for a slot-templated lifecycle. That is a real,
      un-papered-over gap; see task C123's report for why it is out of this
      task's scope (it is an authoring-surface change to `PhaseBuilder`/
      `phase()`, not to closure resolution).
    * `on_failure` (a phase routing back to an earlier phase, e.g.
      standard_sdlc's validate -> develop) has no equivalent in `dag()`,
      which only ever advances or halts. It is preserved verbatim in the
      phase payload for when Phase C's interpreter exists to read it.
    * `dag()` gates every edge on `{"op":"is_null","field":"error"}`
      (C4's failure-halting default). `loop.phases()` carries no such
      default — each phase's own `gate` config is its advancement
      condition, exactly as `@loop_template` already worked. Two different
      graph shapes, two different edge semantics; merging them into one
      would have silently changed `@loop_template`'s behaviour, which the
      task's guardrails forbid.
    """
    phases: tuple[PhaseBuilder, ...]
    slots: tuple[SlotBuilder, ...] = ()
    repeat_config: dict | None = None
    output_names: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {"phases": [p.to_payload(order=i) for i, p in enumerate(self.phases)]}

    def params_payload(self) -> list:
        return [s.to_payload() for s in self.slots]

    def repeat(self, *, max_cycles: int | str | None = None, convergence: dict | None = None) -> "PhaseGraphExpr":
        """Same chain method as `GraphExpr.repeat` — see its docstring. Kept
        alongside `phases(..., repeat_config=...)` rather than replacing it:
        that kwarg form is what `standard_sdlc.py` already authors through
        today (Phase B), and the task's guardrails forbid changing `@loop`'s
        existing behaviour to add this one.
        """
        return dataclasses.replace(self, repeat_config=_repeat_config_dict(max_cycles, convergence))

    def outputs(self, *names: str) -> "PhaseGraphExpr":
        """Same chain method as `GraphExpr.outputs` — see its docstring."""
        _reject_blank_names(names)
        return dataclasses.replace(self, output_names=names)


def phases(
    *phase_specs: PhaseBuilder,
    slots: Iterable[SlotBuilder] = (),
    repeat_config: dict | None = None,
) -> PhaseGraphExpr:
    """Build a phased Loop — the `@loop_template` shape, authored through
    `@loop`. `slots` fold into `LoopDefinition.params` (a field that already
    existed; no new wire concept). `repeat_config` folds into
    `LoopDefinition.repeat_config` directly from author-supplied content —
    it is NOT produced by a `.repeat()` chain method, which still does not
    exist (Phase C). `@loop_template`'s `change_summary` has no home in
    `LoopDefinition` and is dropped; record that in the report, do not
    silently swallow it elsewhere.
    """
    if not phase_specs:
        raise ValueError("loop.phases() requires at least one phase")
    return PhaseGraphExpr(
        phases=tuple(phase_specs), slots=tuple(slots), repeat_config=repeat_config
    )


_SUPPORTED_EXECUTION_MODES = frozenset({"standard", "sandbox", "observer"})
EXECUTION_MODES = _SUPPORTED_EXECUTION_MODES


def _validate_execution_mode(execution_mode: str | None) -> str | None:
    """Reject unknown execution modes at authoring time rather than failing late at runtime."""
    if execution_mode is None:
        return None
    if execution_mode not in _SUPPORTED_EXECUTION_MODES:
        raise ValueError(
            f"unsupported execution_mode {execution_mode!r}; "
            f"expected one of {sorted(_SUPPORTED_EXECUTION_MODES)}"
        )
    return execution_mode


@dataclass
class LoopDefinition:
    name: str
    description: str
    graph: GraphExpr | PhaseGraphExpr
    params: dict | list = field(default_factory=dict)
    # Populated from `.outputs(...)` (Task C123's chain method on both
    # GraphExpr and PhaseGraphExpr); empty when the author never called it.
    # Validated against the `state_fields` registry at PUBLISH time in
    # context-service (`POST /loops`), not here — see `GraphExpr.outputs`'s
    # docstring for why the DSL cannot do that check itself.
    outputs: list = field(default_factory=list)
    # Absent (not `{}`) unless `.repeat()` was called: "runs once" and "repeats
    # with nothing configured" are different facts. Set either by
    # `loop.phases(..., repeat_config=...)` (the Phase B `@loop_template`
    # merge, still supported unchanged) or by the `.repeat(...)` chain method
    # (Task C123) on the returned GraphExpr/PhaseGraphExpr — never defaulted
    # to `{}` by this class itself.
    repeat_config: dict | None = None
    # Absent (None) unless explicitly set (e.g. "observer"); preserves exact
    # backward-compatible dict output for existing sandbox-mode loops.
    execution_mode: str | None = None

    def to_dict(self) -> dict:
        payload = {
            "name": self.name,
            "description": self.description,
            "graph": self.graph.to_dict(),
            "params": self.params,
            "outputs": self.outputs,
        }
        if self.repeat_config is not None:
            payload["repeat_config"] = self.repeat_config
        if self.execution_mode is not None:
            payload["execution_mode"] = self.execution_mode
        return payload


def loop(
    *,
    name: str,
    description: str = "",
    execution_mode: str | None = None,
) -> Callable:
    """Decorate a function that returns a graph expression — either
    `loop.dag(...)` (a flat, pin-compilable DAG) or `loop.phases(...)` (a
    phased/repeating loop, folded in from `@loop_template` — see that
    function's docstring for what does and does not carry over). The
    decorated function gains `.to_dict()`, producing the publish payload.
    """
    validated_mode = _validate_execution_mode(execution_mode)

    def decorator(fn: Callable[[], GraphExpr | PhaseGraphExpr]) -> Callable[[], GraphExpr | PhaseGraphExpr]:
        graph_expr = fn()
        definition = _definition_from(name, description, graph_expr, fn.__name__, validated_mode)
        fn.to_dict = definition.to_dict
        fn._loop_def = definition
        return fn

    return decorator


def _definition_from(
    name: str,
    description: str,
    graph_expr: GraphExpr | PhaseGraphExpr,
    fn_name: str,
    execution_mode: str | None = None,
) -> LoopDefinition:
    if isinstance(graph_expr, GraphExpr):
        return LoopDefinition(
            name=name,
            description=description,
            graph=graph_expr,
            outputs=list(graph_expr.output_names),
            repeat_config=graph_expr.repeat_config,
            execution_mode=execution_mode,
        )
    if isinstance(graph_expr, PhaseGraphExpr):
        return LoopDefinition(
            name=name,
            description=description,
            graph=graph_expr,
            params=graph_expr.params_payload(),
            outputs=list(graph_expr.output_names),
            repeat_config=graph_expr.repeat_config,
            execution_mode=execution_mode,
        )
    raise TypeError(
        f"@loop function '{fn_name}' must return a graph expression "
        f"(loop.dag(...) or loop.phases(...)); got {type(graph_expr).__name__}"
    )


loop.dag = dag
loop.when = when
loop.when_field = when_field
loop.all_of = all_of
loop.any_of = any_of
loop.phases = phases
loop.loop_ref = loop_ref
