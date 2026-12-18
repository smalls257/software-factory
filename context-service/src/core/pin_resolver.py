"""Pure closure resolution: walk a Loop version's graph, resolve every ref to
an exact version via an injected `fetch`. A nested loop becomes a `kind:
"loop"` node of its own, carrying its whole sub-closure — it used to
flatten a nested loop's leaves into the parent's node set and drop the
nested loop's own edges entirely; composition core slice 5 repairs that.

WHY PURE: the closure walk is the correctness spine of a pin — `pins.closure`
must carry an exact version for every ref reachable from the graph, with no
latest-fallback anywhere. Keeping `resolve_closure` a pure function over
`fetch` (no DB, no HTTP) means that completeness guarantee is testable with a
dict-backed stub — a broken walk is caught by a fast unit test, not
discovered live against a torn pin (see test_pin_resolver.py).

Ref grammar: "kind:name@version", e.g. "agent:coder@1". kind is one of
agent | action | gate | loop. A ref never omits its version — an author who
wants a Loop's dependency to float would defeat the entire point of a pin.
"""
import re

from .engines import RESERVED_RUN_PARAMS
from .phase_routes import phase_edges

_REF_PATTERN = re.compile(r"^(agent|action|gate|loop):([^@]+)@(\d+)$")

# A slot placeholder ("${dev_lifecycle}") is legal wherever a pinned ref is —
# its value does not exist until pin-cut (Fable ruling #2), so it is not
# itself a grammar violation the way a bare "loop:intake" is.
_PLACEHOLDER_PATTERN = re.compile(r"^\$\{([^}]+)\}$")

# A slot default / bound value naming a lifecycle ref is authored WITHOUT the
# "kind:" prefix (e.g. "localhost_deploy@1", not "loop:localhost_deploy@1") —
# the kind is implied by the slot's own `type: "lifecycle_ref"` declaration,
# the same way a phase's `lifecycles=[...]` entry never asks the author to
# spell "loop:" themselves (see factory_sdk.dsl.phase._pinned_lifecycle_ref).
_BARE_VERSIONED_REF = re.compile(r"^[^@\s]+@\d+$")

# Design's rule: "loops nest loops; agents, actions and skills are leaves;
# depth-capped at 3." Enforced at publish (loop_repository.py), not here —
# this module stays I/O-free, so it cannot itself walk a chain of
# already-published Loop versions.
MAX_LOOP_NESTING_DEPTH = 3

# `gate()` is an SDK authoring verb the graph still spells. The closure it
# resolves to carries three kinds only; suspension is a declared property.
_GATE_AUTHORING_KIND = "gate"


class RefNotFound(Exception):
    """A ref named in a Loop's graph does not resolve to an exact version.

    Raised, never swallowed: an unresolved ref at run time defeats the whole
    point of a pin (see the spec's error-handling section). There is no
    latest-fallback anywhere in this module — on a miss, `fetch` raises this,
    and `resolve_closure` propagates it untouched. A phase's `lifecycles`
    entry that is a bare name (`"intake"`) or an unresolved `${slot}`
    placeholder is "malformed ref" for the same reason: it is not pinned to
    an exact version, so it cannot enter a closure that promises one.
    """


class LoopCycleError(Exception):
    """A Loop's nested-loop refs form a cycle instead of a DAG.

    Raised rather than silently truncated: a `seen`-set guard that just skips
    a repeat visit is indistinguishable, from the caller's side, from a
    closure that legitimately converged (two sibling loops nesting the same
    third loop — a diamond, not a cycle). Silently treating both the same way
    would hide a real authoring mistake behind a closure that "looks" complete
    but recursed forever internally before this guard existed. The chain
    named in the message is the actual ref path that closed the loop.
    """


class LoopNestingTooDeep(Exception):
    """A Loop's loop-ref chain nests deeper than `MAX_LOOP_NESTING_DEPTH`
    already-published Loops. Raised at publish (loop_repository.py) naming
    the chain — a hard error, not a warning, per the design's "depth-capped
    at 3" rule; there is no partial/best-effort publish of an over-deep
    Loop.
    """


class UnpinnedLifecycleRef(Exception):
    """A literal (non-`${slot}`) ref in a Loop's graph is not pinned to an
    exact version. Raised at PUBLISH — the ruling's "publish validates
    grammar" half: `lifecycles=["intake"]` becomes `"loop:intake"` (SDK's
    `_pinned_lifecycle_ref` marks the kind, not the pinning) and must be
    rejected before it can ever be stored, not discovered later as a
    RefNotFound at cut. Naming the ref and the moment (publish) is the
    guardrail: no ambiguity about which of publish/cut let it through.
    """


class UnpinnedSlotDefault(Exception):
    """A `type: "lifecycle_ref"` slot's `default` is authored but not pinned
    to an exact version. A ref-typed default IS an authored ref (rule A of
    the ruling), so it validates to pinned grammar at publish exactly like a
    literal lifecycle ref — the fact that it is reached indirectly, through
    a slot, does not make it any less a human act of version selection.
    """


class UnpinnedBoundValue(Exception):
    """A bound_params value substituted for a `${slot}` placeholder (or the
    slot's own default, when the pin's `bound_params` did not override it)
    is not pinned to an exact version. Raised at CUT — symmetric with
    `/pins`'s existing top-level check that the pin's own `loop` field must
    be 'name@version': a version reached through a slot binding is no less
    a human act of version selection than the top-level one, and gets the
    same rejection rather than being allowed to float.
    """


class UndeclaredSlot(Exception):
    """A `${slot}` placeholder names a slot the Loop's own `params` does not
    declare. Raised at publish: an undeclared placeholder can never be
    substituted at cut (there is no default to fall back to and no bound
    value can be validated against a slot that does not exist), so letting
    it through to a stored, "successfully published" row would defer a
    guaranteed failure to a moment the author is no longer looking at this
    definition.
    """


class ReservedSlotName(Exception):
    """A Loop declares a slot whose name the run chooses (`engine`, `sandbox_mode`,
    `keep_sandbox_on_failure`). Raised at publish: a published, immutable version that
    declares one would freeze a choice that must stay per-run, which is the defect run-time
    engine choice removes.
    """


class UnboundRequiredSlot(Exception):
    """A declared slot with no default was not bound at pin cut.

    Without this check the slot resolved to None and failed later under another
    name — UnresolvedRepeatBudget for a budget, RefNotFound for a lifecycle_ref —
    so the operator was sent to the wrong place. The SDK always emits a
    `default` key (None when unauthored), so absent and null mean the same thing.
    """


class UnresolvedRepeatBudget(ValueError):
    """`repeat_config.max_cycles` did not resolve to an integer at cut.

    A `${slot}` with no bound value and no default survives substitution as
    the literal string "${max_cycles}". LoopRunWorkflow compares the budget
    against a cycle number, so an unsubstituted placeholder would never match
    and the loop would run to its own step ceiling instead of its declared
    budget — the budget silently absent rather than loudly wrong. Fork 4
    gives the budget to LoopRunWorkflow alone, which means cut is the last
    place that can still refuse a budget nobody can honour.
    """


class MalformedGraph(Exception):
    """A Loop's `graph` does not match any structural shape a walker over it
    can handle — not a grammar or registry failure (those are
    `validate_ref_grammar`'s and `loop_repository`'s jobs), just: is this
    edge a pair or a dict, is this condition's `and`/`or` a list, is this
    node a ref string or a `{"ref": ...}` dict. Raised at PUBLISH, before
    any walker (`_walk_nesting_depth`, `_other_fields_in_condition`,
    `resolve_closure`) ever has to defend itself against a shape it cannot
    parse — the router's own docstring promises every publish rejection is
    "a bad request against the registry's current state, not a server
    defect"; an unhandled TypeError deep in a walker breaks that promise.
    Every raise names the offending path (e.g. "graph.edges[2].condition.and")
    so an author can act on it without reading this module's source.
    """


def validate_graph_shape(graph) -> None:
    """Publish-time structural gate: does `graph` have a shape every walker
    over it (`_walk_nesting_depth`, `_other_fields_in_condition`,
    `resolve_closure`, this module's own `top_level_refs`) can defend
    against, before any of them run? No I/O — callable from a pure unit
    test, same discipline as `validate_ref_grammar` beside it.

    Deliberately NOT a full graph-language schema: this checks container
    types only (list-vs-dict-vs-str), never whether a ref resolves, a
    version exists, or a field is registered — those gates already exist
    (`validate_ref_grammar`, `_validate_outputs`, `_validate_other_fields`,
    `_validate_nesting_depth`) and are not this function's job. Tightening
    further, toward a discriminated-union schema, would reject legacy edge
    shapes (`[source, target]` pairs) real publish history already carries
    — see `test_legacy_pair_form_edges_from_published_history_are_valid`.
    """
    if not isinstance(graph, dict):
        raise MalformedGraph(f"graph must be an object; got {type(graph).__name__}")
    if "edges" in graph:
        _validate_edges(graph["edges"])
    if "nodes" in graph:
        _validate_node_list(graph["nodes"], "graph.nodes")
    if "phases" in graph:
        _validate_phases(graph["phases"])


def _validate_edges(edges) -> None:
    if not isinstance(edges, list):
        raise MalformedGraph(f"graph.edges must be a list; got {type(edges).__name__}")
    for index, edge in enumerate(edges):
        _validate_edge(edge, f"graph.edges[{index}]")


def _validate_edge(edge, path: str) -> None:
    """An edge is either a legacy `[source, target]` pair (no condition
    possible — `_collect_other_fields` only ever reads `.condition` off a
    dict) or a `{"source", "target", "condition"?}` dict (`_Edge.to_dict()`).
    Anything else is a shape none of the walkers this gate protects can
    consume."""
    if isinstance(edge, (list, tuple)):
        if len(edge) != 2:
            raise MalformedGraph(f"{path} pair-form edge must have exactly 2 elements; got {len(edge)}")
        return
    if isinstance(edge, dict):
        if "condition" in edge:
            _validate_condition(edge["condition"], f"{path}.condition")
        return
    raise MalformedGraph(f"{path} must be a [source, target] pair or a dict; got {type(edge).__name__}")


def _validate_condition(condition, path: str) -> None:
    """A condition node is a dict; `and`/`or`, when present, name a list of
    further condition nodes (`loop.all_of`/`loop.any_of` — arbitrarily deep
    per their own docstrings). This is the exact recursion
    `_other_fields_in_condition` performs unguarded today — `{"and": 5}`
    500s there because `for sub in condition["and"]` iterates a non-list.
    """
    if not isinstance(condition, dict):
        raise MalformedGraph(f"{path} must be a dict; got {type(condition).__name__}")
    if "and" in condition:
        _validate_combinator(condition["and"], f"{path}.and")
    if "or" in condition:
        _validate_combinator(condition["or"], f"{path}.or")


def _validate_combinator(value, path: str) -> None:
    if not isinstance(value, list):
        raise MalformedGraph(f"{path} must be a list; got {type(value).__name__}")
    for index, sub_condition in enumerate(value):
        _validate_condition(sub_condition, f"{path}[{index}]")


def _validate_node_list(nodes, path: str) -> None:
    if not isinstance(nodes, list):
        raise MalformedGraph(f"{path} must be a list; got {type(nodes).__name__}")
    for index, node in enumerate(nodes):
        _validate_ref_entry(node, f"{path}[{index}]")


def _validate_ref_entry(node, path: str) -> None:
    """A `dag()` node or a phase's `lifecycles` entry: a bare ref string, or
    `{"ref": str, ...}` (a node with authored params, task F3; a phase's
    lifecycle entry, `PhaseBuilder.to_payload`). Nothing about whether the
    ref itself is pinned or resolves — that is `validate_ref_grammar`'s and
    `resolve_closure`'s job."""
    if isinstance(node, str):
        return
    if isinstance(node, dict) and isinstance(node.get("ref"), str):
        return
    raise MalformedGraph(f"{path} must be a ref string or {{'ref': str}}; got {node!r}")


def _validate_phases(phases) -> None:
    if not isinstance(phases, list):
        raise MalformedGraph(f"graph.phases must be a list; got {type(phases).__name__}")
    for index, phase in enumerate(phases):
        _validate_phase(phase, f"graph.phases[{index}]")


def _validate_phase(phase, path: str) -> None:
    if not isinstance(phase, dict):
        raise MalformedGraph(f"{path} must be a dict; got {type(phase).__name__}")
    lifecycles = phase.get("lifecycles")
    if lifecycles is not None:
        _validate_node_list(lifecycles, f"{path}.lifecycles")


def validate_ref_grammar(graph: dict, params) -> None:
    """Publish-time grammar gate: PUBLISH VALIDATES, CUT RESOLVES (Fable
    ruling #2) — this function never resolves a ref to a definition, it only
    checks that every literal *phase lifecycle* ref this graph carries is
    already pinned, and every `${slot}` placeholder names a slot that
    actually exists. No I/O: callable from a pure unit test, and cheap
    enough to run before a publish transaction ever opens a connection (see
    loop_repository.py).

    Scoped to `phases()`-shaped graphs only — a `lifecycles=[...]` entry is
    loop-kind by construction and the only ref form the SDK's
    `PhaseBuilder._pinned_lifecycle_ref` prefixes with "loop:" (see that
    function's docstring). `dag()`-shaped graphs' `nodes` are a different,
    pre-existing authoring surface this task does not touch — the SDK's own
    `NodeRef` machinery already forces "name@version" at build time there,
    and applying this gate to `nodes` too would reject test/legacy fixtures
    that predate the SDK's own ref grammar (bare `"coder"`, not
    `"agent:coder@1"`) for a reason unrelated to slot/version pinning.
    """
    _reject_reserved_slots(params)
    if "phases" not in graph:
        return
    declared_slots = _declared_slot_names(params)
    for ref in _phase_lifecycle_refs(graph["phases"]):
        placeholder = _PLACEHOLDER_PATTERN.match(ref) if isinstance(ref, str) else None
        if placeholder:
            _require_declared_slot(placeholder.group(1), declared_slots)
            continue
        _require_pinned_literal(ref)
    _validate_slot_defaults(params)


def _require_declared_slot(slot_name: str, declared_slots: set) -> None:
    if slot_name not in declared_slots:
        raise UndeclaredSlot(
            f"'${{{slot_name}}}' names a slot that is not declared in this Loop's params"
        )


def _require_pinned_literal(ref: str) -> None:
    if not isinstance(ref, str) or not _REF_PATTERN.match(ref):
        raise UnpinnedLifecycleRef(
            f"lifecycle ref '{ref}' is not pinned to an exact version (expected kind:name@version)"
        )


def _reject_reserved_slots(params) -> None:
    if not isinstance(params, list):
        return
    for p in params:
        slot = p.get("name") or p.get("key") if isinstance(p, dict) else None
        if slot in RESERVED_RUN_PARAMS:
            raise ReservedSlotName(
                f"slot '{slot}' is reserved: the run's placement sets it, so a Loop may not declare it"
            )


def _declared_slot_names(params) -> set:
    if not isinstance(params, list):
        return set()
    return {p["name"] for p in params if isinstance(p, dict) and p.get("name")}


def _validate_slot_defaults(params) -> None:
    if not isinstance(params, list):
        return
    for p in params:
        if not isinstance(p, dict) or p.get("type") != "lifecycle_ref":
            continue
        default = p.get("default")
        if default is None:
            continue
        if not isinstance(default, str) or not _BARE_VERSIONED_REF.match(default):
            raise UnpinnedSlotDefault(
                f"slot '{p.get('name')}' default '{default}' is not pinned to an exact "
                f"version (expected name@version)"
            )


def try_parse_loop_ref(ref: str) -> tuple[str, int] | None:
    """Like `parse_ref`, but for callers that must tolerate refs outside the
    pinned "kind:name@version" grammar without raising — a phase's
    `lifecycles` entry can legitimately be a bare lifecycle name or an
    unresolved `${slot}` placeholder (see `RefNotFound`'s docstring); depth
    validation only cares about *loop*-kind nesting and must not treat an
    unrelated authoring gap (a not-yet-pinnable lifecycle ref) as its own
    failure. Returns `None` for anything that is not a pinned `loop:` ref,
    never raises.
    """
    match = _REF_PATTERN.match(ref)
    if not match or match.group(1) != "loop":
        return None
    return match.group(2), int(match.group(3))


def _require_bound_slots(params, bound_params: dict) -> None:
    if not isinstance(params, list):
        return
    unbound = [
        p["name"] for p in params
        if isinstance(p, dict) and p.get("name") and p.get("default") is None
        and p["name"] not in bound_params
    ]
    if unbound:
        raise UnboundRequiredSlot(f"required slots not bound: {', '.join(sorted(unbound))}")


def resolve_closure(loop_version: dict, bound_params: dict, fetch) -> dict:
    """Resolve a Loop version's graph into an exact version for every ref it
    reaches — each leaf resolved directly, each nested loop resolved into
    its own `kind: "loop"` node carrying its own sub-closure.

    Returns a dict carrying the loop version's identity, the bound params —
    part of the closure because two runs of the same loop version with
    different params are different pins (the migration's stated reason for
    hashing bound_params into content_hash) — and the deduped, transitively
    resolved node set.

    `graph` is either `dag()`'s shape (`{"nodes": [...], "edges": [...]}`) or
    `phases()`'s shape (`{"phases": [...]}`, each phase naming its lifecycle
    refs) — `top_level_refs` reads whichever is present, so a phased Loop's
    nested lifecycle Loops resolve transitively the same way a dag()'s
    nested loop_ref()s do (Task C123 closes the gap Phase B left open: phased
    loops published but were not pin-cuttable).

    `${slot}` PLACEHOLDERS ARE SUBSTITUTED HERE, ONCE, BEFORE THE WALK reads
    this graph's own top-level refs (see `substitute_slot_refs`) — the same
    substitution is applied again to every NESTED loop's own graph the walk
    fetches (`_recurse_into_loop`), using this same `bound_params`, because a
    nested loop can carry its own unresolved slot placeholders (e.g. a Loop
    bound into its own slot re-encounters its own placeholder one level
    down). This is still "exactly once, at cut" per graph — never a second
    resolution pass, never a system-chosen version. A top-level slot with no
    bound value and no default never reaches substitution:
    `_require_bound_slots` raises `UnboundRequiredSlot` first, naming the
    slot. Only a NESTED loop's own unfilled placeholder is still left as
    `${slot}`, for `parse_ref` to raise `RefNotFound` on downstream.

    DEPTH AND CYCLES ARE ENFORCED HERE TOO, over this substituted closure —
    not only at publish (loop_repository.py, which only ever saw a
    `loop_ref()`-nested chain the *publisher* wrote). A slot-supplied ref
    adds nesting the publisher never saw: binding a Loop into its own slot,
    or into a slot chain past `MAX_LOOP_NESTING_DEPTH`, is a bypass publish
    validation cannot catch (the Fable ruling's "the trap nobody named").
    """
    _require_bound_slots(loop_version.get("params"), bound_params)
    graph = substitute_slot_refs(loop_version.get("graph") or {}, loop_version.get("params"), bound_params)
    top_refs = top_level_refs(graph)
    resolved: dict[str, dict] = {}
    _walk_refs(
        top_refs, fetch, resolved, resolving=set(), chain=(), depth=1,
        bound_params={**_shared_slot_defaults(loop_version.get("params")), **bound_params},
        params_by_ref=_dag_node_params(graph, loop_version.get("params"), bound_params),
    )
    closure = {
        "loop_version_id": loop_version.get("id"),
        "bound_params": bound_params,
        "entry_node": _entry_node_name(graph.get("entry_node"), top_refs, resolved),
        "nodes": list(resolved.values()),
        "edges": _normalize_edges(_authored_edges(graph), resolved),
        # In the closure, not joined from loop_versions at read: the budget and
        # the carry's name list decide what the run does, so they belong inside
        # the hashed artifact (design Fork 7).
        "repeat_config": substitute_repeat_config(
            loop_version.get("repeat_config"), loop_version.get("params"), bound_params
        ),
        "outputs": list(loop_version.get("outputs") or []),
    }
    if "phases" in graph:
        closure["phases"] = graph["phases"]
    if exec_mode := loop_version.get("execution_mode") or graph.get("execution_mode"):
        closure["execution_mode"] = exec_mode
    return closure


def substitute_slot_refs(graph: dict, params, bound_params: dict) -> dict:
    """Replace every `${slot}` phase-lifecycle placeholder with its bound (or
    default) value, pinned to the "loop:name@version" grammar the walk
    expects. A `dag()`-shaped graph carries no such placeholders and
    round-trips unchanged — only `phases()`-shaped graphs have them.

    Not recursive by itself: called once per graph the walk touches (the
    top-level loop_version's graph, and again for every nested loop's own
    graph in `_recurse_into_loop`), always against the SAME `bound_params` —
    a pin has exactly one set of bound params, and every slot of the same
    name anywhere in the closure means the same thing (mirrors D6's "one
    definition of a name" principle, applied to slots instead of outputs).
    """
    if "phases" not in graph:
        return graph
    defaults = _slot_defaults(params)
    return {
        **graph,
        "phases": [_substitute_phase(phase, bound_params, defaults) for phase in graph["phases"]],
    }


def substitute_repeat_config(repeat_config, params, bound_params: dict) -> dict | None:
    """Resolve `${slot}` inside repeat_config against the pin's bound params.

    Separate from substitute_slot_refs because that function is graph-shaped
    (phases -> lifecycles -> ref) and returns early for a dag() graph, while
    repeat_config is shape-independent: standard_sdlc.py carries a slot here
    on a dag() loop.
    """
    if not repeat_config:
        return repeat_config
    max_cycles = repeat_config.get("max_cycles")
    if max_cycles is None:
        return repeat_config
    resolved = _resolved_slot_value(max_cycles, params, bound_params)
    if not isinstance(resolved, int) or isinstance(resolved, bool):
        raise UnresolvedRepeatBudget(
            f"repeat_config.max_cycles resolved to {resolved!r}, not an integer — "
            "a budget the run cannot compare against a cycle number"
        )
    return {**repeat_config, "max_cycles": resolved}


def _resolved_slot_value(value, params, bound_params: dict):
    """A literal passes through; a "${slot}" resolves against bound params
    then the slot's declared default."""
    if not isinstance(value, str):
        return value
    placeholder = _PLACEHOLDER_PATTERN.match(value)
    if not placeholder:
        return value
    slot = placeholder.group(1)
    defaults = _slot_defaults(params)
    return bound_params.get(slot, defaults.get(slot))


def _slot_defaults(params) -> dict:
    if not isinstance(params, list):
        return {}
    return {p["name"]: p.get("default") for p in params if isinstance(p, dict) and p.get("name")}


def _substitute_phase(phase: dict, bound_params: dict, defaults: dict) -> dict:
    lifecycles = phase.get("lifecycles") or []
    return {
        **phase,
        "lifecycles": [_substitute_lifecycle(lc, bound_params, defaults) for lc in lifecycles],
    }


def _substitute_lifecycle(lifecycle, bound_params: dict, defaults: dict):
    ref = lifecycle.get("ref") if isinstance(lifecycle, dict) else lifecycle
    if not isinstance(ref, str):
        return lifecycle
    placeholder = _PLACEHOLDER_PATTERN.match(ref)
    if not placeholder:
        return lifecycle
    slot_name = placeholder.group(1)
    value = bound_params.get(slot_name, defaults.get(slot_name))
    if value is None:
        # No bound value and no default: left as "${slot}" — parse_ref
        # raises RefNotFound on it downstream, same as any other
        # unresolvable ref. Never a system-chosen version here.
        return lifecycle
    pinned = f"loop:{_require_pinned_bound_value(slot_name, value)}"
    return {**lifecycle, "ref": pinned} if isinstance(lifecycle, dict) else pinned


def _require_pinned_bound_value(slot_name: str, value: str) -> str:
    if not isinstance(value, str) or not _BARE_VERSIONED_REF.match(value):
        raise UnpinnedBoundValue(
            f"slot '{slot_name}' bound to '{value}', which is not pinned to an exact "
            f"version (expected name@version) — symmetric with /pins's top-level check"
        )
    return value


def top_level_refs(graph: dict) -> list[str]:
    """Every ref this graph names at its own top level, whichever authoring
    shape produced it. `dag()` graphs carry `"nodes"`; `phases()` graphs
    carry no `"nodes"` key at all — each phase's `lifecycles` list is where
    its refs live instead (see `PhaseBuilder.to_payload`:
    `"lifecycles": [{"ref": ref}, ...]`).

    A `dag()` node entry is either a bare ref string or, since task F3,
    `{"ref": ..., "params": {...}}` (`factory_sdk.dsl.loop._node_dict`) for a
    node the author gave params — this function always returns bare ref
    strings either way; `_dag_node_params` below is the params-shaped sibling
    read wherever a caller needs the params, not just the ref.
    """
    if "phases" in graph:
        return _phase_lifecycle_refs(graph["phases"])
    return [_dag_ref(n) for n in graph.get("nodes", [])]


def _dag_ref(node) -> str:
    return node["ref"] if isinstance(node, dict) else node


def _interpolate_node_params(node_params: dict, slot_defaults: dict, bound_params: dict) -> dict:
    out: dict = {}
    for key, val in node_params.items():
        if isinstance(val, str) and (m := _PLACEHOLDER_PATTERN.match(val)):
            slot_name = m.group(1)
            if slot_name in bound_params and bound_params[slot_name] is not None:
                out[key] = bound_params[slot_name]
                continue
            if slot_name in slot_defaults and slot_defaults[slot_name] is not None:
                out[key] = slot_defaults[slot_name]
                continue
        out[key] = val
    return out


def _dag_node_params(graph: dict, loop_params=None, bound_params: dict | None = None) -> dict[str, dict]:
    """ref -> authored params (with `${slot}` values interpolated against
    `bound_params` and `loop_params` defaults), for every `dag()` node that
    declared any."""
    if "phases" in graph:
        return {}
    defaults = _slot_defaults(loop_params)
    bound = bound_params or {}
    return {
        node["ref"]: _interpolate_node_params(node["params"], defaults, bound)
        for node in graph.get("nodes", [])
        if isinstance(node, dict) and node.get("params")
    }


def _phase_lifecycle_refs(phases: list[dict]) -> list[str]:
    refs = []
    for phase in phases:
        for lifecycle in phase.get("lifecycles", []) or []:
            ref = lifecycle.get("ref") if isinstance(lifecycle, dict) else lifecycle
            if ref:
                refs.append(ref)
    return refs


def _authored_edges(graph: dict) -> list[dict]:
    return phase_edges(graph["phases"]) if "phases" in graph else graph.get("edges", [])


def _shared_slot_defaults(params) -> dict:
    """Plain slot defaults (the stack, a URL) reach nested loops; a nested loop picks its own child loops."""
    plain = [p for p in params if p.get("type") != "lifecycle_ref"] if isinstance(params, list) else []
    return {name: value for name, value in _slot_defaults(plain).items() if value is not None}


def _normalize_edges(edges: list[dict], resolved: dict) -> list[dict]:
    """Edges are authored against ref strings ("agent:coder@1" -> "action:pr@1"),
    same as entry_node -- but closure["nodes"] only ever carries a leaf's bare
    `name` (see _leaf_entry). Left un-translated, PinCompiler's graph override
    would declare nodes by bare id but edges by ref string, and
    the worker's graph build (factory/pipeline/graph.py, PipelineGraph) rejects that
    combination outright: "Edge source '...' is not a declared node". The
    tracer's live run caught this the same way it caught the un-normalized
    entry_node -- both are the same class of bug, entry_node just has no edge
    partner to disagree with.
    """
    as_dicts = [edge if isinstance(edge, dict) else {"source": edge[0], "target": edge[1]} for edge in edges]
    return [
        {**edge, "source": _leaf_name(edge["source"], resolved), "target": _leaf_name(edge["target"], resolved)}
        for edge in as_dicts
    ]


def _leaf_name(ref: str, resolved: dict) -> str:
    entry = resolved.get(ref)
    return entry["name"] if entry is not None else ref


def _walk_refs(
    refs: list[str],
    fetch,
    resolved: dict,
    resolving: set,
    chain: tuple[str, ...],
    depth: int,
    bound_params: dict,
    params_by_ref: dict | None = None,
) -> None:
    """Resolve each ref; recurse into nested loops so each one becomes a
    `kind: "loop"` node carrying its own resolved sub-closure — a closure
    that is not transitive is not a closure.

    `resolving` is the *active* ancestor chain — the loop refs currently
    being walked into. A ref reappearing here is a genuine cycle (A -> B ->
    A): raise, naming the chain, rather than truncate silently. A ref
    reappearing *outside* the active chain (a diamond: A -> C and B -> C) is
    not a cycle — it is walked again, deliberately: each nested loop's
    sub-closure is data embedded in its parent node, never a reference to a
    shared one, so two parents nesting the same loop each need their own
    embedded copy. There is therefore no second set memoizing "already
    walked" the way there was when every leaf joined one flat, shared dict.

    Depth is ALSO capped here (`_recurse_into_loop`), mirroring
    `loop_repository._walk_nesting_depth`'s publish-time cap exactly (same
    `MAX_LOOP_NESTING_DEPTH`, same "depth+1 > cap" test starting from
    depth=1 at the top-level loop). Publish's cap only ever saw a
    `loop_ref()`-nested chain the publisher wrote; a `${slot}` binding adds
    nesting that chain never contained, so cut must enforce the cap too, over
    the substituted closure — otherwise slot substitution is a bypass.
    """
    params_by_ref = params_by_ref or {}
    for ref in refs:
        kind, name, version = parse_ref(ref)
        if kind == "loop":
            _recurse_into_loop(
                ref, fetch, resolved, resolving, chain, depth, bound_params, params_by_ref.get(ref)
            )
        else:
            definition = fetch(kind, name, version)
            resolved[ref] = _leaf_entry(kind, name, version, definition, params_by_ref.get(ref))


def _recurse_into_loop(
    ref: str,
    fetch,
    resolved: dict,
    resolving: set,
    chain: tuple[str, ...],
    depth: int,
    bound_params: dict,
    node_params: dict | None = None,
) -> None:
    """Resolve a nested loop into a node of its own, carrying its whole
    sub-closure.

    It used to flatten: the child's leaves joined the parent's node set and
    the loop ref itself vanished, so `kind: "loop"` could never appear in a
    closure and the child's edges were dropped outright (_normalize_edges
    only ever read the top-level graph). A closure that silently loses the
    wiring of what it claims to contain is worse than one that refuses.
    Isolated execution of these nodes is slice 5b's; slice 5 only has to stop
    lying about them.
    """
    if ref in resolving:
        raise LoopCycleError(f"loop nesting cycle: {' -> '.join(chain + (ref,))}")
    next_chain = chain + (ref,)
    if depth + 1 > MAX_LOOP_NESTING_DEPTH:
        raise LoopNestingTooDeep(
            f"loop nesting exceeds max depth {MAX_LOOP_NESTING_DEPTH}: {' -> '.join(next_chain)}"
        )
    kind, name, version = parse_ref(ref)
    definition = fetch(kind, name, version)
    resolving.add(ref)
    resolved[ref] = _nested_loop_entry(
        name, version, definition, fetch, resolving, next_chain, depth, bound_params, node_params,
    )
    resolving.discard(ref)


def _nested_loop_entry(
    name: str, version: int, definition: dict, fetch, resolving: set,
    chain: tuple[str, ...], depth: int, bound_params: dict, node_params: dict | None = None,
) -> dict:
    """The nested loop's own resolved closure, walked with its OWN node set
    so its leaves and edges stay inside it rather than joining the parent's.

    Substitutes the nested loop's OWN slot placeholders against the same
    pin-wide bound_params — a nested loop can carry unresolved `${slot}`s of
    its own (see resolve_closure's docstring: this is what makes a
    self-bound loop surface as a cycle here rather than a RefNotFound one
    level down).
    """
    nested_graph = substitute_slot_refs(
        (definition or {}).get("graph") or {}, (definition or {}).get("params"), bound_params
    )
    nested_refs = top_level_refs(nested_graph)
    nested_resolved: dict[str, dict] = {}
    _walk_refs(
        nested_refs, fetch, nested_resolved, resolving, chain, depth + 1,
        bound_params,
        params_by_ref=_dag_node_params(nested_graph, (definition or {}).get("params"), bound_params),
    )
    sub_closure = {
        "entry_node": _entry_node_name(nested_graph.get("entry_node"), nested_refs, nested_resolved),
        "nodes": list(nested_resolved.values()),
        "edges": _normalize_edges(_authored_edges(nested_graph), nested_resolved),
        "repeat_config": substitute_repeat_config(
            (definition or {}).get("repeat_config"), (definition or {}).get("params"), bound_params
        ),
        "outputs": list((definition or {}).get("outputs") or []),
    }
    if nested_mode := (definition or {}).get("execution_mode") or nested_graph.get("execution_mode"):
        sub_closure["execution_mode"] = nested_mode
    return {
        "id": name,
        "kind": "loop",
        "name": name,
        "version": version,
        # The parent authored these params on the loop node; dropping them would
        # hand the child a run that ignores what its author set.
        "config": {"params": node_params} if node_params else {},
        "closure": sub_closure,
    }


def _leaf_entry(kind: str, name: str, version: int, definition: dict, params: dict | None = None) -> dict:
    """A closure leaf: the registry-resolved `config`, plus the node's own
    authored params when it declared any.

    A `gate:` ref becomes an `action` node carrying `config.suspends = True`.
    `gate` is an authoring verb, not a closure kind (design Fork 1): the
    execution difference is "does this node suspend the run", so that is what
    the closure records. _fetch_definition already reads a gate: ref from
    catalog_nodes, the identical branch action: takes, so nothing about
    fetching changes here.

    The authored params (task F3) nest under `config["params"]` — the same key
    `factory/blueprints/catalog_node_runner.py`'s legacy `override_config.params`
    already used, reused rather than inventing a second name for the same
    concept. No `params` key at all when the node declared none: a catalog
    node's own `ctx.get("params") or {}` read must behave exactly as it did
    before this channel existed, not see a silently-defaulted empty dict that
    looks authored. `suspends` follows the same absent-versus-empty rule for
    the same reason — a non-gate node carries no `suspends` key, not `False`.
    """
    config = definition.get("config", {}) if isinstance(definition, dict) else {}
    if params:
        config = {**config, "params": params}
    if kind == _GATE_AUTHORING_KIND:
        return {"id": name, "kind": "action", "name": name, "version": version,
                "config": {**config, "suspends": True}}
    return {"id": name, "kind": kind, "name": name, "version": version, "config": config}


def parse_ref(ref: str) -> tuple[str, str, int]:
    """Split "kind:name@version" into its parts. Shared with pin_repository's
    transactional pre-fetch so the two walks agree on ref grammar rather than
    each parsing it independently."""
    match = _REF_PATTERN.match(ref)
    if not match:
        raise RefNotFound(f"malformed ref (expected kind:name@version): {ref}")
    kind, name, version = match.groups()
    return kind, name, int(version)


def _entry_node_name(explicit_ref: str | None, top_refs: list[str], resolved: dict) -> str | None:
    """`closure["nodes"]` carries each leaf's bare `name`, never its
    "kind:name@version" ref (see `_leaf_entry`) -- every consumer downstream
    (PinCompiler, TaskExecutionWorkflow) looks up entry_node against those
    bare ids. An explicit graph.entry_node is a ref string, so it must be
    translated through `resolved` the same way the no-entry-declared default
    already is via `_first_leaf_name`, or the two paths would hand the
    compiler two different id vocabularies for the same field.
    """
    if explicit_ref and explicit_ref in resolved:
        return resolved[explicit_ref]["name"]
    return _first_leaf_name(top_refs, resolved)


def _first_leaf_name(top_refs: list[str], resolved: dict) -> str | None:
    """Best-effort entry_node when the graph declares none explicitly: the
    first top-level ref that resolved to a leaf (skips a leading nested loop,
    whose own leaves — not the loop ref itself — populate `resolved`)."""
    for ref in top_refs:
        entry = resolved.get(ref)
        if entry is not None:
            return entry["name"]
    return None
