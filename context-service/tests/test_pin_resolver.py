"""The closure walk. Pure: dicts in, dict out, fetch injected.

A pin exists to say "this exact set of versions". Every test here defends that
sentence against a specific way of breaking it.
"""
import pytest

from src.core.pin_resolver import (
    LoopCycleError,
    LoopNestingTooDeep,
    MalformedGraph,
    RefNotFound,
    UndeclaredSlot,
    UnpinnedBoundValue,
    UnpinnedLifecycleRef,
    UnboundRequiredSlot,
    UnpinnedSlotDefault,
    UnresolvedRepeatBudget,
    resolve_closure,
    validate_graph_shape,
    validate_ref_grammar,
)

# name@version -> definition dict, keyed by the full "kind:name@version" ref
# so a stub fetch can look itself up without any extra bookkeeping.
_DEFINITIONS = {
    "agent:coder@1": {"config": {"model": "reasoning-large"}},
    "agent:reviewer@1": {"config": {}},
    "loop:sub@1": {"graph": {"nodes": ["agent:coder@1"], "edges": []}},
    # Depth 2: outer -> sub -> coder. Depth caps at 3 at publish time (spec's
    # error-handling section); this fixture proves the walk generalises past
    # a single hop rather than just handling the one-level case it happens
    # to be tested with elsewhere. (Review round 1, Finding 3.)
    "loop:outer@1": {"graph": {"nodes": ["loop:sub@1"], "edges": []}},
}


def _loop_version(refs=None, entry_node=None):
    refs = ["agent:coder@1", "agent:reviewer@1"] if refs is None else refs
    return {
        "id": "lv-1",
        "graph": {"entry_node": entry_node, "nodes": refs, "edges": []},
    }


def _nested_loop_version():
    return _loop_version(refs=["loop:sub@1"])


def _stub(definitions=None):
    """A dict-backed fetch: the whole test harness. Misses raise RefNotFound
    naming the ref that was asked for, exactly as a real fetch must."""
    defs = _DEFINITIONS if definitions is None else definitions

    def fetch(kind, name, version):
        ref = f"{kind}:{name}@{version}"
        if ref not in defs:
            raise RefNotFound(f"{name}@{version}")
        return defs[ref]

    return fetch


def _walk(closure):
    return closure["nodes"]


def _names(closure):
    return [f"{n['kind']}:{n['name']}@{n['version']}" for n in closure["nodes"]]


def test_every_ref_in_the_closure_carries_an_exact_version():
    closure = resolve_closure(_loop_version(), {}, fetch=_stub())
    for entry in _walk(closure):
        assert entry["version"] is not None, f"unresolved ref: {entry['name']}"


def test_a_missing_ref_raises_and_names_itself():
    """Never 'latest'. An unresolved ref at run time defeats the entire tier."""
    with pytest.raises(RefNotFound, match="coder@7"):
        resolve_closure(_loop_version(refs=["agent:coder@7"]), {}, fetch=_stub())


def test_a_transitive_ref_is_included():
    """A loop nesting a loop retains the nested loop as its own node, which
    carries the inner loop's leaves in its own sub-closure — flattening
    dropped this into the parent's node set; slice 5 stops that (see
    test_a_nested_loop_stays_a_node_instead_of_being_flattened below)."""
    closure = resolve_closure(_nested_loop_version(), {}, fetch=_stub())
    [loop_node] = closure["nodes"]
    assert loop_node["kind"] == "loop"
    assert "agent:coder@1" in [
        f"{n['kind']}:{n['name']}@{n['version']}" for n in loop_node["closure"]["nodes"]
    ]


def test_a_depth_two_transitive_ref_is_included():
    """loop -> loop -> agent: the deepest leaf must surface inside its own
    loop node's sub-closure, nested two levels deep — proving the general
    recursive claim rather than the one-hop instance
    test_a_transitive_ref_is_included already covers."""
    closure = resolve_closure(_loop_version(refs=["loop:outer@1"]), {}, fetch=_stub())
    [outer_node] = closure["nodes"]
    [sub_node] = outer_node["closure"]["nodes"]
    assert outer_node["kind"] == "loop" and sub_node["kind"] == "loop"
    assert "agent:coder@1" in [
        f"{n['kind']}:{n['name']}@{n['version']}" for n in sub_node["closure"]["nodes"]
    ]


def test_the_same_ref_appearing_twice_resolves_once():
    closure = resolve_closure(
        _loop_version(refs=["agent:coder@1", "agent:coder@1"]), {}, fetch=_stub()
    )
    assert _names(closure).count("agent:coder@1") == 1


def test_explicit_entry_node_is_normalized_to_the_leafs_bare_name():
    """closure['nodes'] stores each leaf's bare name (see _leaf_entry), never
    its "kind:name@version" ref -- an explicit graph.entry_node naming a ref
    must resolve through the same table, or PinCompiler would receive an
    entry_node that matches nothing in nodes (Task A7's tracer run caught
    this: the un-normalized ref made every compiled override unusable)."""
    closure = resolve_closure(
        _loop_version(entry_node="agent:coder@1"), {}, fetch=_stub()
    )
    assert closure["entry_node"] == "coder"


def test_edges_are_normalized_to_leaf_bare_names_like_entry_node():
    """Same defect class as entry_node normalization -- edges are authored
    against ref strings but closure['nodes'] carries bare names only. An
    un-translated edge source/target matches no declared node id downstream
    (factory/temporal_workflow.PipelineGraph rejects it outright); the
    tracer's live run caught this."""
    loop_version = _loop_version(
        refs=["agent:coder@1", "agent:reviewer@1"],
        entry_node="agent:coder@1",
    )
    loop_version["graph"]["edges"] = [{"source": "agent:coder@1", "target": "agent:reviewer@1"}]

    closure = resolve_closure(loop_version, {}, fetch=_stub())

    assert closure["edges"] == [{"source": "coder", "target": "reviewer"}]


def test_bound_params_are_part_of_the_closure():
    """Two runs of the same loop version with different params are different
    pins — otherwise the hash cannot mean 'this exact run configuration'."""
    a = resolve_closure(_loop_version(), {"max_cycles": 3}, fetch=_stub())
    b = resolve_closure(_loop_version(), {"max_cycles": 5}, fetch=_stub())
    assert a != b


class TestDagNodeParams:
    """Composition-core slice 3, task F3: dag()-authored per-node params
    (the SDK's `action("x@1", params={...})`) must reach the closure leaf's
    own `config` — the channel task F2 found missing when localhost_deploy's
    LOCALHOST_* params were dropped converting to `@loop`.
    """

    def test_a_node_with_authored_params_carries_them_in_its_leaf_config(self):
        loop_version = {
            "id": "lv-params",
            "graph": {
                "entry_node": "action:build_docker_image@1",
                "nodes": [
                    {
                        "ref": "action:build_docker_image@1",
                        "params": {"registry": "localhost:5500", "image": "app"},
                    }
                ],
                "edges": [],
            },
        }
        definitions = {
            **_DEFINITIONS,
            "action:build_docker_image@1": {"config": {"function_ref": "factory.catalog_nodes.build_docker_image"}},
        }
        closure = resolve_closure(loop_version, {}, fetch=_stub(definitions))
        [leaf] = closure["nodes"]
        assert leaf["config"]["params"] == {"registry": "localhost:5500", "image": "app"}
        # The registry-sourced content survives alongside the authored params —
        # this channel augments a leaf's config, it does not replace it.
        assert leaf["config"]["function_ref"] == "factory.catalog_nodes.build_docker_image"

    def test_a_node_with_no_authored_params_has_no_params_key(self):
        """No silent defaulting to `{}` on every leaf — only a node that
        actually declared params gets a `params` key in its config, so a
        catalog node's own `ctx.get("params") or {}` read behaves exactly
        as it did before this channel existed."""
        closure = resolve_closure(_loop_version(refs=["agent:coder@1"]), {}, fetch=_stub())
        [leaf] = closure["nodes"]
        assert "params" not in leaf["config"]

    def test_params_on_a_nested_loops_own_nodes_reach_that_loops_leaf_too(self):
        """A dag()-shaped nested loop can author its own node params — the
        walk must thread them through `_nested_loop_entry`'s own sub-closure
        walk, not only the top-level graph's own nodes list."""
        definitions = {
            **_DEFINITIONS,
            "loop:with_params@1": {
                "graph": {
                    "entry_node": "action:deploy_local_compose@1",
                    "nodes": [
                        {"ref": "action:deploy_local_compose@1", "params": {"url": "http://localhost:18080"}}
                    ],
                    "edges": [],
                }
            },
            "action:deploy_local_compose@1": {"config": {}},
        }
        loop_version = {"id": "lv-nest", "graph": {"nodes": ["loop:with_params@1"], "edges": []}}
        closure = resolve_closure(loop_version, {}, fetch=_stub(definitions))
        [loop_node] = closure["nodes"]
        [leaf] = loop_node["closure"]["nodes"]
        assert leaf["config"]["params"] == {"url": "http://localhost:18080"}

    def test_params_authored_on_a_nested_loop_node_appear_in_the_cut_closure(self):
        """Dropping them (`"config": {}`) let a parent set a child's param and
        have the run ignore it."""
        loop_version = {
            "id": "lv-nest-params",
            "graph": {"nodes": [{"ref": "loop:sub@1", "params": {"stack": "go"}}], "edges": []},
        }
        closure = resolve_closure(loop_version, {}, fetch=_stub())
        [loop_node] = closure["nodes"]
        assert loop_node["config"] == {"params": {"stack": "go"}}

    def test_legacy_pair_form_edges_are_cut_as_dict_edges(self):
        """Publish accepts `[source, target]` pairs, so cut must too; it used to
        raise TypeError on them."""
        loop_version = {"id": "lv-pairs", "graph": {"nodes": ["loop:sub@1"], "edges": [["loop:sub@1", "END"]]}}
        closure = resolve_closure(loop_version, {}, fetch=_stub())
        assert closure["edges"] == [{"source": "sub", "target": "END"}]

    def test_a_nested_loop_node_with_no_params_keeps_an_empty_config(self):
        [loop_node] = resolve_closure(_nested_loop_version(), {}, fetch=_stub())["nodes"]
        assert loop_node["config"] == {}

    def test_two_closures_differing_only_in_one_nodes_params_hash_differently(self):
        """The load-bearing proof: params ride in the closure's content, not
        just alongside it, so `closure_content_hash` — the exact function
        `pin_repository.cut_pin` calls — disagrees on two graphs whose only
        difference is one node's params."""
        from src.implementations.pin_repository import closure_content_hash

        def _closure(port: str) -> dict:
            loop_version = {
                "id": "lv-hash",
                "graph": {
                    "entry_node": "action:build_docker_image@1",
                    "nodes": [{"ref": "action:build_docker_image@1", "params": {"host_port": port}}],
                    "edges": [],
                },
            }
            definitions = {**_DEFINITIONS, "action:build_docker_image@1": {"config": {}}}
            return resolve_closure(loop_version, {}, fetch=_stub(definitions))

        assert closure_content_hash(_closure("18080")) != closure_content_hash(_closure("18081"))


class TestPhasedLoopsArePinCuttable:
    """Task C123 closes the gap Phase B recorded: `loop.phases(...)`
    published but was not pin-cuttable, because the closure walk only ever
    read `graph["nodes"]` and a phase graph has no such key — its refs live
    in each phase's `lifecycles` list instead.
    """

    _PHASE_DEFINITIONS = {
        **_DEFINITIONS,
        "loop:intake@1": {"graph": {"nodes": ["agent:coder@1"], "edges": []}},
    }

    def _phased_loop_version(self):
        return {
            "id": "lv-phased",
            "graph": {
                "phases": [
                    {
                        "id": "intake",
                        "lifecycles": [{"ref": "loop:intake@1"}],
                    },
                    {
                        "id": "develop",
                        "lifecycles": [{"ref": "agent:reviewer@1"}],
                    },
                ]
            },
        }

    def test_a_phased_loops_lifecycle_refs_are_pin_cuttable(self):
        closure = resolve_closure(
            self._phased_loop_version(), {}, fetch=_stub(self._PHASE_DEFINITIONS)
        )
        assert _names(closure) == ["agent:reviewer@1"] or "agent:reviewer@1" in _names(closure)

    def test_a_phased_loops_nested_loops_leaves_appear_in_the_closure(self):
        """The inner loop (`loop:intake@1`, itself a dag() nesting
        `agent:coder@1`) referenced from a phase's `lifecycles` must be
        walked transitively, exactly like a `loop_ref()` nested inside
        `dag()` already is — a phase's lifecycle ref names a whole Loop, not
        a leaf. It stays a `kind: "loop"` node of its own now, carrying
        `agent:coder@1` in its own sub-closure rather than flattened in."""
        closure = resolve_closure(
            self._phased_loop_version(), {}, fetch=_stub(self._PHASE_DEFINITIONS)
        )
        intake_node = next(n for n in closure["nodes"] if n["kind"] == "loop")
        assert "agent:coder@1" in [
            f"{n['kind']}:{n['name']}@{n['version']}" for n in intake_node["closure"]["nodes"]
        ]

    def test_a_bare_unpinned_lifecycle_name_raises_naming_itself(self):
        """standard_sdlc.py (the live consumer) still authors bare names
        (`lifecycles=["intake"]`) and `${slot}` placeholders
        (`lifecycles=["${dev_lifecycle}"]`) — neither is pinned to an exact
        version, so neither can enter a closure that promises one. This must
        fail loudly (naming the bad ref), never silently drop the phase."""
        loop_version = {
            "id": "lv-unpinned",
            "graph": {"phases": [{"id": "intake", "lifecycles": [{"ref": "intake"}]}]},
        }
        with pytest.raises(RefNotFound, match="intake"):
            resolve_closure(loop_version, {}, fetch=_stub(self._PHASE_DEFINITIONS))


class TestLoopNestingCycles:
    """Task C123's prove-it-can-fail #2: a cycle in the loop graph must raise
    rather than recurse forever. The pre-fix guard (a single `seen_loops` set
    that just skips a repeat visit) cannot tell a cycle apart from a diamond
    (two sibling loops both nesting the same third loop) — it silently
    "succeeds" on both. These tests bind on the raise; test_a_transitive_ref_
    is_included and test_a_depth_two_transitive_ref_is_included above already
    bind on the diamond-safe non-cycle case still working.
    """

    def test_a_self_referential_loop_raises(self):
        definitions = {
            **_DEFINITIONS,
            "loop:selfref@1": {"graph": {"nodes": ["loop:selfref@1"], "edges": []}},
        }
        loop_version = {"id": "lv-cycle", "graph": {"nodes": ["loop:selfref@1"], "edges": []}}

        with pytest.raises(LoopCycleError, match="selfref"):
            resolve_closure(loop_version, {}, fetch=_stub(definitions))

    def test_a_two_loop_cycle_raises(self):
        definitions = {
            **_DEFINITIONS,
            "loop:a@1": {"graph": {"nodes": ["loop:b@1"], "edges": []}},
            "loop:b@1": {"graph": {"nodes": ["loop:a@1"], "edges": []}},
        }
        loop_version = {"id": "lv-cycle2", "graph": {"nodes": ["loop:a@1"], "edges": []}}

        with pytest.raises(LoopCycleError, match="loop:a@1 -> loop:b@1 -> loop:a@1"):
            resolve_closure(loop_version, {}, fetch=_stub(definitions))

    def test_a_diamond_is_not_a_cycle(self):
        """Two loops nesting the same third loop must not raise — this is the
        exact case a naive shared `seen` set would misdiagnose as a cycle.

        Each occurrence gets its OWN embedded sub-closure now (sub-closures
        are data in the parent node, never a reference to a shared one — see
        design §3.4), so `shared` legitimately appears once inside `left`'s
        sub-closure and once inside `right`'s, rather than once globally."""
        definitions = {
            **_DEFINITIONS,
            "loop:shared@1": {"graph": {"nodes": ["agent:coder@1"], "edges": []}},
            "loop:left@1": {"graph": {"nodes": ["loop:shared@1"], "edges": []}},
            "loop:right@1": {"graph": {"nodes": ["loop:shared@1"], "edges": []}},
        }
        loop_version = {
            "id": "lv-diamond",
            "graph": {"nodes": ["loop:left@1", "loop:right@1"], "edges": []},
        }

        closure = resolve_closure(loop_version, {}, fetch=_stub(definitions))

        for parent in closure["nodes"]:
            assert parent["kind"] == "loop"
            [shared_node] = parent["closure"]["nodes"]
            assert shared_node["kind"] == "loop"
            assert [n["id"] for n in shared_node["closure"]["nodes"]] == ["coder"]


class TestPublishTimeRefGrammar:
    """Task F1 — publish VALIDATES grammar, cut RESOLVES (Fable ruling #2).
    `validate_ref_grammar` is the pure, publish-time gate context-service's
    loop_repository calls before ever writing a row; it never reaches a
    registry, so a bare/undeclared ref is rejected before any I/O.
    """

    _SLOT_PARAMS = [
        {"name": "dev_lifecycle", "type": "lifecycle_ref", "default": "localhost_deploy@1"},
    ]

    def test_a_pinned_literal_lifecycle_ref_is_valid(self):
        graph = {"phases": [{"id": "intake", "lifecycles": [{"ref": "loop:intake@1"}]}]}
        validate_ref_grammar(graph, params=[])  # must not raise

    def test_a_bare_literal_lifecycle_ref_raises_naming_it_and_lacks_a_version(self):
        graph = {"phases": [{"id": "intake", "lifecycles": [{"ref": "loop:intake"}]}]}
        with pytest.raises(UnpinnedLifecycleRef, match="loop:intake"):
            validate_ref_grammar(graph, params=[])

    def test_a_pinned_ref_typed_slot_default_is_valid(self):
        graph = {"phases": [{"id": "develop", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]}
        validate_ref_grammar(graph, params=self._SLOT_PARAMS)  # must not raise

    def test_a_bare_ref_typed_slot_default_raises_naming_the_slot(self):
        params = [{"name": "dev_lifecycle", "type": "lifecycle_ref", "default": "localhost_deploy"}]
        graph = {"phases": [{"id": "develop", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]}
        with pytest.raises(UnpinnedSlotDefault, match="dev_lifecycle"):
            validate_ref_grammar(graph, params=params)

    def test_a_slot_placeholder_naming_an_undeclared_slot_raises(self):
        graph = {"phases": [{"id": "develop", "lifecycles": [{"ref": "${missing_slot}"}]}]}
        with pytest.raises(UndeclaredSlot, match="missing_slot"):
            validate_ref_grammar(graph, params=[])

    def test_a_slot_placeholder_naming_a_declared_slot_is_valid(self):
        graph = {"phases": [{"id": "develop", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]}
        validate_ref_grammar(graph, params=self._SLOT_PARAMS)  # must not raise

    def test_a_dag_graphs_already_pinned_nodes_are_valid(self):
        """dag()-shaped graphs authored through the SDK are always already
        pinned (NodeRef requires 'name@version' at build time) — the grammar
        gate still walks them (defense against a non-SDK publisher), and a
        well-formed dag() graph must not be rejected."""
        validate_ref_grammar({"nodes": ["agent:coder@1"], "edges": []}, params={})


class TestCutTimeSlotSubstitution:
    """Task F1 — cut RESOLVES: `${slot}` placeholders are substituted with
    `bound_params` (or the slot's own default) exactly once, before the
    closure walk, inside resolve_closure. This is the pure half of the same
    behavior test_pin_repository.py proves end to end against the live DB.
    """

    _SLOT_DEFS = {
        "loop:localhost_deploy@1": {"graph": {"nodes": ["agent:coder@1"], "edges": []}},
        "loop:other_deploy@1": {"graph": {"nodes": ["agent:reviewer@1"], "edges": []}},
    }

    def _slotted_loop_version(self, default="localhost_deploy@1"):
        return {
            "id": "lv-slotted",
            "graph": {"phases": [{"id": "develop", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]},
            "params": [{"name": "dev_lifecycle", "type": "lifecycle_ref", "default": default}],
        }

    def test_an_unfilled_placeholder_falls_back_to_the_slot_default(self):
        closure = resolve_closure(
            self._slotted_loop_version(), {}, fetch=_stub({**_DEFINITIONS, **self._SLOT_DEFS})
        )
        loop_node = next(n for n in closure["nodes"] if n["kind"] == "loop")
        assert "agent:coder@1" in [
            f"{n['kind']}:{n['name']}@{n['version']}" for n in loop_node["closure"]["nodes"]
        ]

    def test_a_bound_param_overrides_the_slot_default(self):
        closure = resolve_closure(
            self._slotted_loop_version(),
            {"dev_lifecycle": "other_deploy@1"},
            fetch=_stub({**_DEFINITIONS, **self._SLOT_DEFS}),
        )
        loop_node = next(n for n in closure["nodes"] if n["kind"] == "loop")
        nested_names = [f"{n['kind']}:{n['name']}@{n['version']}" for n in loop_node["closure"]["nodes"]]
        assert "agent:reviewer@1" in nested_names
        assert "agent:coder@1" not in nested_names

    def test_a_bare_bound_value_raises_symmetric_with_pins_top_level_check(self):
        with pytest.raises(UnpinnedBoundValue, match="dev_lifecycle"):
            resolve_closure(
                self._slotted_loop_version(),
                {"dev_lifecycle": "other_deploy"},
                fetch=_stub({**_DEFINITIONS, **self._SLOT_DEFS}),
            )

    def test_an_unfilled_placeholder_with_no_default_raises_unbound_required_slot(self):
        with pytest.raises(UnboundRequiredSlot, match="dev_lifecycle"):
            resolve_closure(
                self._slotted_loop_version(default=None), {}, fetch=_stub({**_DEFINITIONS, **self._SLOT_DEFS})
            )


class TestSlotSubstitutionDepthAndCycleBypass:
    """THE TRAP THE RULING NAMED: depth and cycles are enforced at publish
    (loop_repository.py) over a `loop_ref()`-nested chain the publisher
    wrote — but a `${slot}` binding adds nesting the publisher never saw.
    Without enforcement here too, binding a Loop into its own slot (or past
    the depth cap) would blow past a cap publish validation blessed.
    """

    def test_binding_a_loop_into_its_own_slot_raises_loop_cycle_error(self):
        """standard-sdlc@1 binds its own `dev_lifecycle` slot to
        standard-sdlc@1 itself — the exact self-reference the ruling names.
        Use a real fetch stub with a timeout-worthy shape: the pre-fix
        `seen`-set guard would recurse forever here; LoopCycleError must fire
        instead."""
        self_ref_loop = {
            "id": "lv-selfbound",
            "graph": {"phases": [{"id": "develop", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]},
            "params": [{"name": "dev_lifecycle", "type": "lifecycle_ref", "default": None}],
        }
        definitions = {**_DEFINITIONS, "loop:standard-sdlc@1": self_ref_loop}

        with pytest.raises(LoopCycleError, match="standard-sdlc@1"):
            resolve_closure(
                self_ref_loop, {"dev_lifecycle": "standard-sdlc@1"}, fetch=_stub(definitions)
            )

    def test_binding_a_chain_past_depth_three_raises_loop_nesting_too_deep(self):
        """Each loop's OWN default (not bound_params — bound_params is one
        flat dict shared pin-wide, so a chain built through bound_params
        overrides alone would immediately self-reference) nests one level
        deeper than the last, past MAX_LOOP_NESTING_DEPTH=3."""
        chain_a = {
            "graph": {"phases": [{"id": "p", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]},
            "params": [{"name": "dev_lifecycle", "type": "lifecycle_ref", "default": "chain-b@1"}],
        }
        chain_b = {
            "graph": {"phases": [{"id": "p", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]},
            "params": [{"name": "dev_lifecycle", "type": "lifecycle_ref", "default": "chain-c@1"}],
        }
        chain_c = {"graph": {"nodes": ["agent:coder@1"], "edges": []}}
        definitions = {
            **_DEFINITIONS,
            "loop:chain-a@1": chain_a,
            "loop:chain-b@1": chain_b,
            "loop:chain-c@1": chain_c,
        }
        top_loop_version = {
            "id": "lv-chain-top",
            "graph": {"phases": [{"id": "p", "lifecycles": [{"ref": "${dev_lifecycle}"}]}]},
            "params": [{"name": "dev_lifecycle", "type": "lifecycle_ref", "default": "chain-a@1"}],
        }

        with pytest.raises(LoopNestingTooDeep, match="chain-a@1 -> loop:chain-b@1 -> loop:chain-c@1"):
            resolve_closure(top_loop_version, {}, fetch=_stub(definitions))


class TestGraphShapeValidation:
    """`validate_graph_shape` — the publish-time structural gate task 4c
    adds. Scope is shape only (list-vs-dict-vs-str), never whether a ref
    resolves — that stays `validate_ref_grammar`'s and the registry gates'
    job. Every one of `_walk_nesting_depth` and `_other_fields_in_condition`
    (loop_repository.py) assumes this shape already holds; a malformed graph
    reaching either today is an unhandled TypeError -> HTTP 500, which is
    the bug this gate closes.
    """

    # -- edges --------------------------------------------------------

    def test_a_well_formed_pair_form_edge_list_is_valid(self):
        graph = {"nodes": ["coder", "reviewer"], "edges": [["coder", "reviewer"]]}
        validate_graph_shape(graph)  # must not raise

    def test_a_well_formed_dict_form_edge_with_condition_is_valid(self):
        graph = {
            "nodes": ["coder", "reviewer"],
            "edges": [{"source": "coder", "target": "reviewer", "condition": {"op": "is_null", "field": "error"}}],
        }
        validate_graph_shape(graph)  # must not raise

    def test_a_graph_with_no_edges_key_at_all_is_valid(self):
        validate_graph_shape({"nodes": ["coder"]})  # must not raise

    def test_a_graph_with_an_empty_edges_list_is_valid(self):
        validate_graph_shape({"nodes": ["coder"], "edges": []})  # must not raise

    def test_a_non_list_edges_value_raises_naming_the_path(self):
        graph = {"nodes": ["coder"], "edges": {"not": "a list"}}
        with pytest.raises(MalformedGraph, match="graph.edges"):
            validate_graph_shape(graph)

    def test_an_edge_entry_that_is_neither_pair_nor_dict_raises_naming_its_index(self):
        graph = {"nodes": ["coder"], "edges": ["not-an-edge"]}
        with pytest.raises(MalformedGraph, match=r"graph\.edges\[0\]"):
            validate_graph_shape(graph)

    # -- conditions -----------------------------------------------------

    def test_a_condition_that_is_not_a_dict_raises(self):
        graph = {"edges": [{"source": "a", "target": "b", "condition": "not-a-dict"}]}
        with pytest.raises(MalformedGraph, match=r"graph\.edges\[0\]\.condition"):
            validate_graph_shape(graph)

    def test_a_non_list_and_value_raises_naming_the_path(self):
        """The exact case that 500s today: `{"and": 5}`."""
        graph = {"edges": [{"source": "a", "target": "b", "condition": {"and": 5}}]}
        with pytest.raises(MalformedGraph, match=r"graph\.edges\[0\]\.condition\.and"):
            validate_graph_shape(graph)

    def test_a_non_list_or_value_raises_naming_the_path(self):
        graph = {"edges": [{"source": "a", "target": "b", "condition": {"or": "nope"}}]}
        with pytest.raises(MalformedGraph, match=r"graph\.edges\[0\]\.condition\.or"):
            validate_graph_shape(graph)

    def test_a_non_dict_predicate_nested_inside_and_raises_naming_its_index(self):
        graph = {"edges": [{"source": "a", "target": "b", "condition": {"and": [5, {"op": "is_null", "field": "x"}]}}]}
        with pytest.raises(MalformedGraph, match=r"graph\.edges\[0\]\.condition\.and\[0\]"):
            validate_graph_shape(graph)

    def test_an_arbitrarily_deep_nested_and_or_condition_is_valid(self):
        condition = {
            "and": [
                {"op": "is_null", "field": "error"},
                {"or": [{"op": "eq", "field": "x", "value": 1}, {"op": "eq", "field": "y", "value": 2}]},
            ]
        }
        graph = {"edges": [{"source": "a", "target": "b", "condition": condition}]}
        validate_graph_shape(graph)  # must not raise

    # -- dag() nodes ------------------------------------------------------

    def test_bare_string_and_ref_dict_node_entries_are_valid(self):
        graph = {"nodes": ["agent:coder@1", {"ref": "agent:reviewer@1", "params": {"k": "v"}}], "edges": []}
        validate_graph_shape(graph)  # must not raise

    def test_a_nodes_entry_that_is_neither_str_nor_ref_dict_raises_naming_its_index(self):
        graph = {"nodes": [5], "edges": []}
        with pytest.raises(MalformedGraph, match=r"graph\.nodes\[0\]"):
            validate_graph_shape(graph)

    def test_a_non_list_nodes_value_raises(self):
        graph = {"nodes": "coder", "edges": []}
        with pytest.raises(MalformedGraph, match="graph.nodes"):
            validate_graph_shape(graph)

    # -- phases() -----------------------------------------------------

    def test_a_well_formed_phases_graph_is_valid(self):
        graph = {"phases": [{"id": "intake", "lifecycles": [{"ref": "loop:intake@1"}]}]}
        validate_graph_shape(graph)  # must not raise

    def test_a_bare_string_lifecycle_entry_is_valid(self):
        graph = {"phases": [{"id": "intake", "lifecycles": ["loop:intake@1"]}]}
        validate_graph_shape(graph)  # must not raise

    def test_a_non_list_phases_value_raises(self):
        with pytest.raises(MalformedGraph, match="graph.phases"):
            validate_graph_shape({"phases": "not-a-list"})

    def test_a_phase_that_is_not_a_dict_raises_naming_its_index(self):
        with pytest.raises(MalformedGraph, match=r"graph\.phases\[0\]"):
            validate_graph_shape({"phases": ["not-a-phase"]})

    def test_a_lifecycle_entry_that_is_neither_str_nor_ref_dict_raises(self):
        graph = {"phases": [{"id": "intake", "lifecycles": [5]}]}
        with pytest.raises(MalformedGraph, match=r"graph\.phases\[0\]\.lifecycles\[0\]"):
            validate_graph_shape(graph)

    # -- graph itself -----------------------------------------------------

    def test_a_non_dict_graph_raises(self):
        with pytest.raises(MalformedGraph, match="graph"):
            validate_graph_shape(["not", "a", "graph"])

    def test_an_empty_graph_is_valid(self):
        validate_graph_shape({})  # must not raise

    # -- every shape the SDK actually emits still publishes fine ----------

    def test_sdk_dag_graph_with_plain_nodes_is_valid(self):
        """loop.dag(agent("coder@1"), action("pr@1")) — GraphExpr.to_dict()'s
        shape: entry_node, bare-string node refs, dict-form edges with an
        `is_null`/`is_not_null` error-gate condition (see loop.py's `dag`)."""
        graph = {
            "entry_node": "agent:coder@1",
            "nodes": ["agent:coder@1", "action:pr@1"],
            "edges": [
                {"source": "agent:coder@1", "target": "action:pr@1", "condition": {"op": "is_null", "field": "error"}},
                {"source": "action:pr@1", "target": "END", "condition": {"op": "is_null", "field": "error"}},
            ],
        }
        validate_graph_shape(graph)  # must not raise

    def test_sdk_dag_graph_with_params_carrying_node_is_valid(self):
        """A node authored with `agent("coder@1", params={...})` serializes
        as `{"ref": ..., "params": {...}}` (`_node_dict`, task F3)."""
        graph = {
            "entry_node": "agent:coder@1",
            "nodes": [{"ref": "agent:coder@1", "params": {"model": "big"}}],
            "edges": [{"source": "agent:coder@1", "target": "END", "condition": {"op": "is_null", "field": "error"}}],
        }
        validate_graph_shape(graph)  # must not raise

    def test_sdk_dag_graph_with_all_of_and_any_of_conditions_is_valid(self):
        """`loop.all_of(...)`/`loop.any_of(...)` produce `{"and": [...]}`/
        `{"or": [...]}` predicate trees — the exact case slice 4's
        `_other_fields_in_condition` walks."""
        graph = {
            "entry_node": "agent:coder@1",
            "nodes": ["agent:coder@1", "action:pr@1"],
            "edges": [
                {
                    "source": "agent:coder@1",
                    "target": "action:pr@1",
                    "condition": {
                        "and": [
                            {"op": "is_null", "field": "error"},
                            {"or": [{"op": "eq", "field": "attempt", "other_field": "max_attempts"}]},
                        ]
                    },
                }
            ],
        }
        validate_graph_shape(graph)  # must not raise

    def test_sdk_phases_graph_with_gate_and_on_failure_is_valid(self):
        """`loop.phases(phase(...))` — `PhaseBuilder.to_payload()`'s full
        shape, gate_config/on_failure/pending_reason included, none of which
        this shape gate cares about beyond `lifecycles`."""
        graph = {
            "phases": [
                {
                    "id": "develop",
                    "name": "develop",
                    "type": "work",
                    "order": 0,
                    "environment": None,
                    "lifecycles": [{"ref": "loop:localhost_deploy@1"}],
                    "gate_config": {"type": "always_done", "params": {}},
                    "on_failure": None,
                    "pending_reason": None,
                },
                {
                    "id": "validate",
                    "name": "validate",
                    "type": "check",
                    "order": 1,
                    "environment": None,
                    "lifecycles": [{"ref": "${dev_lifecycle}"}],
                    "gate_config": {"type": "no_critical_issues", "params": {}},
                    "on_failure": "develop",
                    "pending_reason": None,
                },
            ]
        }
        validate_graph_shape(graph)  # must not raise

    def test_legacy_pair_form_edges_from_published_history_are_valid(self):
        """Migration-era fixtures (`test_loop_repository.py`) publish
        `edges: [["coder", "reviewer"]]` — a bare pair, never a dict. A gate
        that rejected this would reject real publish history, which the
        ruling calls worse than the 500 it replaces."""
        graph = {"nodes": ["coder", "reviewer"], "edges": [["coder", "reviewer"]]}
        validate_graph_shape(graph)  # must not raise


def _repeat_loop_version(**overrides):
    """A minimal dag()-shaped loop version carrying repeat_config/outputs.

    Named distinctly from the module's own `_loop_version(refs, entry_node)`
    helper above (a different, narrower shape used by the pre-existing
    closure-walk tests) rather than overloading that name and silently
    shadowing it for every test defined below this point.
    """
    base = {
        "id": "11111111-1111-1111-1111-111111111111",
        "graph": {"nodes": ["agent:coder@1"], "edges": []},
        "params": [],
        "outputs": ["branch"],
        "repeat_config": {"max_cycles": 3},
    }
    return {**base, **overrides}


def _fetch_agent(kind, name, version):
    return {"config": {"function_ref": f"{name}.run"}}


def test_resolve_closure_carries_repeat_config_and_outputs():
    closure = resolve_closure(_repeat_loop_version(), {}, fetch=_fetch_agent)

    assert closure["repeat_config"] == {"max_cycles": 3}
    assert closure["outputs"] == ["branch"]


def test_resolve_closure_substitutes_max_cycles_slot_in_a_dag_graph():
    """standard_sdlc.py authors repeat_config={"max_cycles": "${max_cycles}"}
    on a dag()-shaped graph, which substitute_slot_refs used to skip
    entirely."""
    version = _repeat_loop_version(
        params=[{"name": "max_cycles", "default": 4}],
        repeat_config={"max_cycles": "${max_cycles}"},
    )

    closure = resolve_closure(version, {"max_cycles": 7}, fetch=_fetch_agent)

    assert closure["repeat_config"] == {"max_cycles": 7}


def test_resolve_closure_uses_the_slot_default_when_unbound():
    version = _repeat_loop_version(
        params=[{"name": "max_cycles", "default": 4}],
        repeat_config={"max_cycles": "${max_cycles}"},
    )

    closure = resolve_closure(version, {}, fetch=_fetch_agent)

    assert closure["repeat_config"] == {"max_cycles": 4}


def test_resolve_closure_rejects_a_max_cycles_that_is_not_an_int():
    """A budget that reaches LoopRunWorkflow as the string "${max_cycles}"
    would be compared against a cycle number and silently never match."""
    version = _repeat_loop_version(
        params=[{"name": "max_cycles", "default": "four"}],
        repeat_config={"max_cycles": "${max_cycles}"},
    )

    with pytest.raises(UnresolvedRepeatBudget) as excinfo:
        resolve_closure(version, {}, fetch=_fetch_agent)

    assert "max_cycles" in str(excinfo.value)


def test_resolve_closure_leaves_repeat_config_none_when_the_loop_runs_once():
    closure = resolve_closure(_repeat_loop_version(repeat_config=None), {}, fetch=_fetch_agent)

    assert closure["repeat_config"] is None


def _fetch_with_nested_loop(kind, name, version):
    if kind == "loop" and name == "inner":
        return {
            "id": "22222222-2222-2222-2222-222222222222",
            "graph": {
                "entry_node": "agent:reviewer@1",
                "nodes": ["agent:reviewer@1", "action:pr@1"],
                "edges": [{"source": "agent:reviewer@1", "target": "action:pr@1"}],
            },
            "params": [],
            "outputs": ["pr_url"],
            "repeat_config": {"max_cycles": 2},
        }
    return {"config": {"function_ref": f"{name}.run"}}


def _outer_with_nested_loop():
    return {
        "id": "33333333-3333-3333-3333-333333333333",
        "graph": {
            "entry_node": "agent:coder@1",
            "nodes": ["agent:coder@1", "loop:inner@1"],
            "edges": [{"source": "agent:coder@1", "target": "loop:inner@1"}],
        },
        "params": [],
        "outputs": ["branch"],
        "repeat_config": None,
    }


def test_a_nested_loop_stays_a_node_instead_of_being_flattened():
    closure = resolve_closure(_outer_with_nested_loop(), {}, fetch=_fetch_with_nested_loop)

    kinds = {node["id"]: node["kind"] for node in closure["nodes"]}
    assert kinds == {"coder": "agent", "inner": "loop"}


def test_a_nested_loops_own_edges_survive_inside_its_sub_closure():
    """Flattening dropped these entirely: _normalize_edges only ever read the
    top-level graph, so a nesting pin resolved to the child's nodes with none
    of the child's wiring."""
    closure = resolve_closure(_outer_with_nested_loop(), {}, fetch=_fetch_with_nested_loop)

    inner = next(node for node in closure["nodes"] if node["kind"] == "loop")
    assert inner["closure"]["entry_node"] == "reviewer"
    assert inner["closure"]["edges"] == [{"source": "reviewer", "target": "pr"}]
    assert [n["id"] for n in inner["closure"]["nodes"]] == ["reviewer", "pr"]


def test_a_nested_loop_carries_its_own_budget_and_outputs():
    closure = resolve_closure(_outer_with_nested_loop(), {}, fetch=_fetch_with_nested_loop)

    inner = next(node for node in closure["nodes"] if node["kind"] == "loop")
    assert inner["closure"]["repeat_config"] == {"max_cycles": 2}
    assert inner["closure"]["outputs"] == ["pr_url"]


def test_a_top_level_edge_to_a_nested_loop_resolves_to_the_loop_node_id():
    closure = resolve_closure(_outer_with_nested_loop(), {}, fetch=_fetch_with_nested_loop)

    assert closure["edges"] == [{"source": "coder", "target": "inner"}]


def test_a_gate_ref_resolves_to_a_suspending_action_node():
    """gate() stays an SDK verb; `gate` is not a closure kind (Fork 1). The
    interpreter's suspends() reads config.suspends, which until now nothing
    anywhere wrote."""
    version = {
        "id": "lv-gate",
        "graph": {"nodes": ["gate:human_gate@1"], "edges": []},
    }

    closure = resolve_closure(version, {}, fetch=lambda k, n, v: {"config": {"node_type": "gate"}})

    node = closure["nodes"][0]
    assert node["kind"] == "action"
    assert node["config"]["suspends"] is True


def test_a_non_gate_ref_declares_no_suspends_key_at_all():
    """Absent, not False: a catalog node's own config read must behave
    exactly as it did before this channel existed."""
    closure = resolve_closure(_loop_version(), {}, fetch=_fetch_agent)

    assert "suspends" not in closure["nodes"][0]["config"]


def test_resolve_closure_names_every_unbound_required_slot():
    version = _repeat_loop_version(
        params=[{"name": "max_cycles"}, {"name": "ticket", "default": None}, {"name": "env", "default": "dev"}],
        repeat_config={"max_cycles": "${max_cycles}"},
    )
    with pytest.raises(UnboundRequiredSlot) as excinfo:
        resolve_closure(version, {}, fetch=_fetch_agent)
    assert "max_cycles" in str(excinfo.value)
    assert "ticket" in str(excinfo.value)
    assert "env" not in str(excinfo.value)


def test_resolve_closure_accepts_bound_required_slots():
    version = _repeat_loop_version(
        params=[{"name": "max_cycles"}],
        repeat_config={"max_cycles": "${max_cycles}"},
    )
    closure = resolve_closure(version, {"max_cycles": 3}, fetch=_fetch_agent)
    assert closure["repeat_config"] == {"max_cycles": 3}
