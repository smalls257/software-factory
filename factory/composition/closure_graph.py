"""Pure translation from a Pin closure to the graph the interpreter walks.

WHY PURE: every routing and kind decision the interpreter makes is decided
here, so a wrong dispatch is caught by a unit test rather than by reading a
live run's outcome. The workflow half (cycle_workflow.py) contains
orchestration and nothing else.

WHY NOT REUSE build_graph_from_resolved: that function reads the *compiled*
override shape, which is Gear 1's rollback lever and must not grow a second
caller with different inputs. A closure carries node kinds; the compiled shape
has thrown them away by construction.
"""
from factory.condition_evaluator import evaluate_condition
from factory.pipeline.graph import EdgeDef, NodeDef, PipelineGraph

KIND_AGENT = "agent"
KIND_ACTION = "action"
KIND_LOOP = "loop"

_KINDS = frozenset({KIND_AGENT, KIND_ACTION, KIND_LOOP})

# `gate` was a fifth ref kind slice 3 carried rather than resolved. Gear 2
# settles it as not-a-kind (design §2): suspension is interpreter behaviour and
# gate policy is a node attribute. Stored graphs still spell `gate:` until
# slice 7's importer migrates them.
_LEGACY_GATE_KIND = "gate"

# attempt / feedback_iteration are budget counters the removed walk-based pipeline
# wrote on every step. No writer for either exists on the interpreted path -- see
# NoInterpretedWriterError's docstring.
_UNWRITABLE_ROUTING_FIELDS = frozenset({"attempt", "feedback_iteration"})


class NoInterpretedWriterError(ValueError):
    """A closure edge condition routes on a field the interpreted path has
    no writer for.

    Per design Sec4 Fork 4, cycle/attempt budgeting belongs to LoopRunWorkflow
    alone -- adding a walker-owned counter here would make the Python
    interpreter a second budget authority. But that means a closure carrying
    the live catalog's coder-retry edge (`error is_not_null AND attempt <= 3`,
    context-service/migrations/023_fix_edge_conditions.sql) would see the
    SAME attempt value on every step: the retry edge matches forever, the
    walk never reaches the escalation edge (`attempt > 3`), and the run dies
    at MAX_PIPELINE_STEPS instead of escalating -- a wedged run, not a
    mislabel. That failure mode is why this raises at graph build rather than
    letting the closure run: there is no correct interpreted-path behavior to
    fall back to here. Graph build's only caller is LoopCycleWorkflow.run, so
    in practice this fires at cycle start, not at pin time -- a Pin can still
    be cut and published carrying a closure that will be refused the moment a
    cycle tries to walk it. Slice 7 translates these conditions to repeat
    semantics; until then such a closure cannot run through LoopCycleWorkflow.
    """


class GateKindNotInterpretableError(ValueError):
    """A closure carries a `kind: gate` node -- the interpreted path has no
    writer for `config.suspends` (nothing in context-service, the SDK, or any
    migration ever produces that key; `sdk/src/factory_sdk/dsl/loop.py`'s
    `gate()` still authors `kind: "gate"`), so reading it as an ordinary
    action would let the walk sail past human approval with no signal that it
    had. That is not a mislabel a caller can shrug off the way a WARNING
    implies -- unlike NoInterpretedWriterError's "wedged run" failure mode,
    this one is a silent skip of a human gate, which is worse. Same
    reasoning as Fork 6, harder consequence, so this raises too rather than
    warning and mapping to `action`. Slice 7's importer owns migrating stored
    `gate:` nodes to the declared `config.suspends` property `suspends()`
    reads.
    """


def _reject_gate_kind_nodes(nodes: list[dict]) -> None:
    """Refuse, naming the node, before the graph is built -- see
    GateKindNotInterpretableError for why this is a hard refusal rather than
    a compat WARNING."""
    for node in nodes:
        if node.get("kind") == _LEGACY_GATE_KIND:
            raise GateKindNotInterpretableError(
                f"node {node.get('id', '<unnamed>')!r} carries kind 'gate', which "
                "is not interpretable -- gate nodes are not yet migrated to the "
                "config.suspends property; slice 7's importer owns their migration"
            )


def _condition_field_names(condition: dict) -> list[str]:
    """Every field / other_field name a condition reads, walking and/or.

    Mirrors context-service's _other_fields_in_condition (Task 4b): the
    condition tree nests through and/or arbitrarily deep, so a shallow
    top-level check would miss a combinator-wrapped reference.
    """
    if "and" in condition:
        return [f for c in condition["and"] for f in _condition_field_names(c)]
    if "or" in condition:
        return [f for c in condition["or"] for f in _condition_field_names(c)]
    return [condition[k] for k in ("field", "other_field") if condition.get(k)]


def _reject_unwritable_routing_fields(edges: list[dict]) -> None:
    """Refuse, naming the edge and the field, before the graph is built."""
    for edge in edges:
        condition = edge.get("condition") or {}
        for field in _condition_field_names(condition):
            if field not in _UNWRITABLE_ROUTING_FIELDS:
                continue
            raise NoInterpretedWriterError(
                f"edge {edge.get('source')!r} -> {edge.get('target')!r} routes on "
                f"field {field!r}, which no writer populates on the interpreted "
                f"path -- slice 7 translates {field!r} conditions to repeat "
                "semantics; until then this closure cannot run through "
                "LoopCycleWorkflow"
            )


def build_graph_from_closure(closure: dict) -> PipelineGraph:
    """A Pin closure's graph, with each edge carrying a live predicate."""
    if "entry_node" not in closure:
        raise KeyError("closure has no 'entry_node' — a graph with no entry cannot be walked")
    raw_edges = closure.get("edges", [])
    _reject_gate_kind_nodes(closure.get("nodes", []))
    _reject_unwritable_routing_fields(raw_edges)
    sources_with_outbound = {e["source"] for e in raw_edges}
    nodes = [
        NodeDef(id=n["id"], type="terminal" if n["id"] not in sources_with_outbound else "work")
        for n in closure.get("nodes", [])
    ]
    return PipelineGraph(
        entry=closure["entry_node"],
        nodes=nodes,
        edges=[_edge_from_closure(e) for e in raw_edges],
    )


def resolve_kind(node: dict) -> str:
    """One of the three interpreter arms, or a raise naming the offender.

    `gate` is refused here too, not just at `build_graph_from_closure`'s
    `_reject_gate_kind_nodes` -- this function is public and unit-tested on
    bare node dicts independent of a full closure, so the same guarantee
    (a gate-kind node can never resolve to KIND_ACTION and run unsupervised)
    has to hold at both call sites, not just the one that happens to run
    first in production. Two checks, one rule: keeping a second, looser rule
    here (warn-and-map) would reopen the exact silent-skip
    GateKindNotInterpretableError exists to close for any caller of this
    function that bypasses graph build.
    """
    kind = node.get("kind")
    if kind in _KINDS:
        return kind
    if kind == _LEGACY_GATE_KIND:
        raise GateKindNotInterpretableError(
            f"node {node.get('id', '<unnamed>')!r} carries kind 'gate', which "
            "is not interpretable -- gate nodes are not yet migrated to the "
            "config.suspends property; slice 7's importer owns their migration"
        )
    raise ValueError(
        f"unknown node kind {kind!r} on node {node.get('id', '<unnamed>')!r} — "
        f"the interpreter dispatches on {sorted(_KINDS)}"
    )


def suspends(node: dict) -> bool:
    """Whether this node pauses the run for a human decision.

    A declared property of the node, not a kind and not a node-id special case:
    `wait_for_approval` is recognised today by its id alone, which makes suspension a
    property of one spelling rather than of what the node is.
    """
    config = node.get("config") or {}
    return bool(config.get("suspends", False))


def _edge_from_closure(edge: dict) -> EdgeDef:
    condition = edge.get("condition", {"always": True})
    return EdgeDef(
        source=edge["source"],
        target=edge["target"],
        condition=str(condition),
        style=edge.get("style", "default"),
        resolve=lambda state, c=condition: bool(evaluate_condition(c, state)),
    )
