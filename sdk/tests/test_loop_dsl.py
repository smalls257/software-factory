"""Tests for the minimum `@loop` DSL (composition-core slice 3, Task A5).

Phase A proves a two-node loop can be authored and produce a dict — nothing
more. Slots, nesting, phases, `.repeat()` and declared outputs arrive in
Phase C once the compile step is proven.

Ref ids are "kind:name@version" (e.g. "agent:coder@1"), matching
context-service's `pin_resolver.parse_ref` grammar exactly — the live
tracer run (Task A7) is what caught this DSL originally emitting node
objects and bare "name@version" ids the resolver could not walk.
"""

import pytest

from factory_sdk.dsl.loop import action, agent, all_of, any_of, build_graph, gate, loop, loop_ref, when


class TestNodeRefs:
    def test_agent_parses_name_and_version(self):
        ref = agent("coder@1")
        assert ref.kind == "agent"
        assert ref.name == "coder"
        assert ref.version == "1"
        assert ref.id == "agent:coder@1"

    def test_action_and_gate_carry_their_own_kind(self):
        assert action("pr@1").kind == "action"
        assert gate("dotnet_gate@1").kind == "gate"
        assert action("pr@1").id == "action:pr@1"
        assert gate("dotnet_gate@1").id == "gate:dotnet_gate@1"

    def test_ref_without_version_raises(self):
        with pytest.raises(ValueError, match="coder"):
            agent("coder")


class TestNodeParams:
    """Composition-core slice 3, task F3: `dag()`/`build_graph()` nodes carry
    a per-node params channel — the gap task F2 disclosed (localhost_deploy's
    LOCALHOST_* env params had no carrier converting from `@lifecycle`).
    """

    def test_node_without_params_serializes_as_bare_ref_string(self):
        @loop(name="l", description="")
        def l():
            return build_graph(
                entry="agent:coder@1", nodes=[agent("coder@1")], edges=[("agent:coder@1", "END")],
            )

        assert l.to_dict()["graph"]["nodes"] == ["agent:coder@1"]

    def test_node_with_params_serializes_as_ref_and_params_object(self):
        @loop(name="l", description="")
        def l():
            node = action("build_docker_image@1", params={"registry": "localhost:5500"})
            return build_graph(entry=node.id, nodes=[node], edges=[(node.id, "END")])

        nodes = l.to_dict()["graph"]["nodes"]
        assert nodes == [
            {"ref": "action:build_docker_image@1", "params": {"registry": "localhost:5500"}}
        ]

    def test_node_id_and_uniqueness_check_ignore_params(self):
        # A node's id is still "kind:name@version" -- params ride alongside,
        # they don't change what makes two nodes "the same" node.
        node = action("build_docker_image@1", params={"registry": "localhost:5500"})
        assert node.id == "action:build_docker_image@1"


class TestLoopDecorator:
    def test_two_node_loop_produces_expected_dict(self):
        @loop(name="standard_sdlc", description="Write it, test it, ship it")
        def standard_sdlc():
            return loop.dag(agent("coder@1"), action("pr@1"))

        payload = standard_sdlc.to_dict()
        error_is_null = {"op": "is_null", "field": "error"}

        assert payload == {
            "name": "standard_sdlc",
            "description": "Write it, test it, ship it",
            "graph": {
                "entry_node": "agent:coder@1",
                "nodes": ["agent:coder@1", "action:pr@1"],
                "edges": [
                    {
                        "source": "agent:coder@1",
                        "target": "action:pr@1",
                        "condition": error_is_null,
                    },
                    {
                        "source": "action:pr@1",
                        "target": "END",
                        "condition": error_is_null,
                    },
                ],
            },
            "params": {},
            "outputs": [],
        }

    def test_repeat_config_absent_when_never_called(self):
        @loop(name="once", description="")
        def once():
            return loop.dag(agent("coder@1"), gate("dotnet_gate@1"))

        payload = once.to_dict()

        assert "repeat_config" not in payload

    def test_three_node_dag_chains_sequential_edges(self):
        @loop(name="three", description="")
        def three():
            return loop.dag(agent("coder@1"), action("quality@1"), gate("dotnet_gate@1"))

        payload = three.to_dict()
        error_is_null = {"op": "is_null", "field": "error"}

        assert payload["graph"]["entry_node"] == "agent:coder@1"
        assert payload["graph"]["edges"] == [
            {
                "source": "agent:coder@1",
                "target": "action:quality@1",
                "condition": error_is_null,
            },
            {
                "source": "action:quality@1",
                "target": "gate:dotnet_gate@1",
                "condition": error_is_null,
            },
            {
                "source": "gate:dotnet_gate@1",
                "target": "END",
                "condition": error_is_null,
            },
        ]


class TestGraphValidation:
    """`build_graph` is the low-level constructor `loop.dag()` sits on top of.

    It mirrors `factory/internal_sdk/graph_builder.py`'s three checks: these
    exist to catch real authoring mistakes in the REPL before any HTTP call.
    """

    def test_dangling_edge_raises_naming_the_edge(self):
        coder = agent("coder@1")
        pr = action("pr@1")

        with pytest.raises(ValueError, match="action:pr@2"):
            build_graph(
                entry="agent:coder@1", nodes=[coder, pr], edges=[("agent:coder@1", "action:pr@2")]
            )

    def test_duplicate_node_id_raises_naming_the_id(self):
        coder = agent("coder@1")

        with pytest.raises(ValueError, match="agent:coder@1"):
            build_graph(entry="agent:coder@1", nodes=[coder, coder], edges=[])

    def test_entry_not_in_nodes_raises_naming_the_entry(self):
        coder = agent("coder@1")
        pr = action("pr@1")

        with pytest.raises(ValueError, match="typo@1"):
            build_graph(
                entry="typo@1",
                nodes=[coder, pr],
                edges=[("agent:coder@1", "action:pr@1")],
            )

    def test_duplicate_via_dag_raises(self):
        coder = agent("coder@1")

        with pytest.raises(ValueError, match="agent:coder@1"):
            loop.dag(coder, coder)

    def test_node_with_no_outbound_edge_and_no_end_raises_naming_the_node(self):
        """The second half of the terminal-edge defect: `build_graph` must not
        validate a graph whose last node has no path to completion. Before the
        fix this passed silently — the runtime is what discovered the bug, via
        a Temporal crash loop, only after the stranded node had already run.
        """
        coder = agent("coder@1")
        pr = action("pr@1")

        with pytest.raises(ValueError, match="action:pr@1"):
            build_graph(
                entry="agent:coder@1", nodes=[coder, pr], edges=[("agent:coder@1", "action:pr@1")]
            )

    def test_single_node_graph_needs_explicit_end_edge(self):
        coder = agent("coder@1")

        with pytest.raises(ValueError, match="agent:coder@1"):
            build_graph(entry="agent:coder@1", nodes=[coder], edges=[])

    def test_edge_to_end_is_not_a_dangling_edge(self):
        coder = agent("coder@1")

        graph = build_graph(entry="agent:coder@1", nodes=[coder], edges=[("agent:coder@1", "END")])

        assert graph.edges[-1].to_dict() == {"source": "agent:coder@1", "target": "END"}


class TestDagCompletability:
    """`dag()`-produced graphs are what the Temporal workflow actually walks
    via `graph.resolve_next` — a node with no outbound edge (or no explicit
    edge to "END") makes that call raise "No outbound edge resolved" the
    moment the node finishes, regardless of how much work already happened.
    These tests bind on that runnable property, not on dict shape, because
    shape-only tests are exactly what let the missing terminal edge ship.
    """

    def test_every_node_has_an_outbound_edge(self):
        @loop(name="standard_sdlc", description="")
        def standard_sdlc():
            return loop.dag(agent("coder@1"), action("quality@1"), gate("dotnet_gate@1"))

        graph = standard_sdlc.to_dict()["graph"]
        edge_sources = {e["source"] for e in graph["edges"]}

        for node_id in graph["nodes"]:
            assert node_id in edge_sources, (
                f"node '{node_id}' has no outbound edge — the runtime cannot "
                f"complete a loop that reaches it"
            )

    def test_last_node_terminates_with_an_explicit_end_edge(self):
        @loop(name="standard_sdlc", description="")
        def standard_sdlc():
            return loop.dag(agent("coder@1"), action("pr@1"))

        graph = standard_sdlc.to_dict()["graph"]
        last_node = graph["nodes"][-1]
        error_is_null = {"op": "is_null", "field": "error"}

        assert {"source": last_node, "target": "END", "condition": error_is_null} in graph["edges"]

    def test_single_node_dag_still_terminates(self):
        @loop(name="solo", description="")
        def solo():
            return loop.dag(agent("coder@1"))

        graph = solo.to_dict()["graph"]

        assert graph["edges"] == [
            {
                "source": "agent:coder@1",
                "target": "END",
                "condition": {"op": "is_null", "field": "error"},
            }
        ]


class TestFailingNodeHalts:
    """Task C4's prove-it-can-fail #1. A live acceptance run opened a pull
    request while the coder node had failed RoleOutputInvalid on every
    attempt, because `loop.dag()` wired every edge as `{"always": true}` —
    the next node ran regardless of the previous one's outcome. Every edge
    `dag()` emits, including the terminal edge to END, must instead gate on
    the source node's own `error` field.
    """

    def test_every_edge_gates_on_the_source_node_not_erroring(self):
        @loop(name="standard_sdlc", description="")
        def standard_sdlc():
            return loop.dag(agent("coder@1"), action("pr@1"))

        edges = standard_sdlc.to_dict()["graph"]["edges"]

        for edge in edges:
            assert edge["condition"] == {"op": "is_null", "field": "error"}, (
                f"edge {edge['source']} -> {edge['target']} must gate on "
                f"error is null, not fire unconditionally"
            )

    def test_no_edge_is_unconditionally_true(self):
        """The exact defect: an edge with no condition (or an explicit
        {"always": true}) fires no matter what state the source node left
        behind. Reverting `dag()` to emit bare (source, target) pairs — its
        pre-fix shape — makes this test fail, which is the point: it is the
        regression guard for the production bug this task exists to close.
        """
        @loop(name="standard_sdlc", description="")
        def standard_sdlc():
            return loop.dag(agent("coder@1"), action("pr@1"))

        edges = standard_sdlc.to_dict()["graph"]["edges"]

        for edge in edges:
            assert edge.get("condition") not in (None, {"always": True})


class TestPredicateValidation:
    """Task C4's prove-it-can-fail #2. An operator `evaluate_condition` does
    not implement must fail loudly at build time, naming the operator and
    field — never widen to something the evaluator silently mishandles.
    """

    def test_unsupported_operator_raises_naming_it_and_the_field(self):
        with pytest.raises(ValueError, match="matches_regex"):
            when("branch_name", "matches_regex", "^feature/")

    def test_missing_value_for_a_valued_operator_raises(self):
        with pytest.raises(ValueError, match="eq"):
            when("attempt", "eq")

    def test_value_supplied_for_a_valueless_operator_raises(self):
        with pytest.raises(ValueError, match="is_null"):
            when("error", "is_null", value=True)

    def test_all_of_composes_supported_predicates(self):
        predicate = all_of(
            when("error", "is_not_null"),
            when("attempt", "lte", 3),
        )
        assert predicate.to_dict() == {
            "and": [
                {"op": "is_not_null", "field": "error"},
                {"op": "lte", "field": "attempt", "value": 3},
            ]
        }

    def test_any_of_requires_at_least_two_predicates(self):
        with pytest.raises(ValueError, match="any_of"):
            any_of(when("error", "is_not_null"))

    def test_build_graph_rejects_an_edge_carrying_an_unsupported_predicate(self):
        """The rejection has to happen before a Predicate can even be built
        (when() itself raises) — this confirms build_graph() never gets the
        chance to accept a raw dict smuggled past when(), by construction:
        EdgeSpec's third slot only accepts a Predicate, not any dict.
        """
        coder = agent("coder@1")
        pr = action("pr@1")

        with pytest.raises(ValueError, match="matches_regex"):
            build_graph(
                entry="agent:coder@1",
                nodes=[coder, pr],
                edges=[("agent:coder@1", "action:pr@1", when("branch", "matches_regex", "x"))],
            )


class TestFailureRouting:
    """Task C4 requirement 3: an author must be able to route
    `error is not null` to a different node instead of letting the loop halt.
    """

    def test_on_error_end_routes_every_node_straight_to_end_on_failure(self):
        @loop(name="guarded", description="")
        def guarded():
            return loop.dag(agent("coder@1"), action("pr@1"), on_error="END")

        edges = guarded.to_dict()["graph"]["edges"]

        assert {
            "source": "agent:coder@1",
            "target": "END",
            "condition": {"op": "is_not_null", "field": "error"},
        } in edges
        assert {
            "source": "action:pr@1",
            "target": "END",
            "condition": {"op": "is_not_null", "field": "error"},
        } in edges

    def test_on_error_node_is_appended_and_terminates_the_loop(self):
        @loop(name="guarded", description="")
        def guarded():
            return loop.dag(
                agent("coder@1"),
                action("pr@1"),
                on_error=gate("dotnet_gate@1"),
            )

        graph = guarded.to_dict()["graph"]

        assert graph["nodes"] == ["agent:coder@1", "action:pr@1", "gate:dotnet_gate@1"]
        assert {
            "source": "agent:coder@1",
            "target": "gate:dotnet_gate@1",
            "condition": {"op": "is_not_null", "field": "error"},
        } in graph["edges"]
        assert {
            "source": "action:pr@1",
            "target": "gate:dotnet_gate@1",
            "condition": {"op": "is_not_null", "field": "error"},
        } in graph["edges"]
        assert {
            "source": "gate:dotnet_gate@1",
            "target": "END",
            "condition": {"always": True},
        } in graph["edges"]


class TestLoopNesting:
    """Task C1: `loop_ref()` nests another already-published Loop as a node
    inside `dag()` — design D5's "loops nest loops; agents/actions/gates are
    leaves". The DSL cannot see what a referenced Loop version contains (no
    I/O here), so depth-capping and cycle-rejection are context-service's
    job (pin_resolver.py / loop_repository.py); this only proves the
    authoring surface exists and produces the same ref shape every other
    node kind does.
    """

    def test_loop_ref_parses_name_and_version_like_other_node_kinds(self):
        ref = loop_ref("sub@1")
        assert ref.kind == "loop"
        assert ref.name == "sub"
        assert ref.version == "1"
        assert ref.id == "loop:sub@1"

    def test_dag_accepts_a_nested_loop_ref_as_a_node(self):
        @loop(name="outer", description="")
        def outer():
            return loop.dag(agent("coder@1"), loop_ref("sub@1"))

        graph = outer.to_dict()["graph"]

        assert "loop:sub@1" in graph["nodes"]
        assert {
            "source": "loop:sub@1",
            "target": "END",
            "condition": {"op": "is_null", "field": "error"},
        } in graph["edges"]

    def test_loop_ref_without_version_raises(self):
        with pytest.raises(ValueError, match="sub"):
            loop_ref("sub")


class TestRepeatChainMethod:
    """Task C2: `.repeat(max_cycles=...)` populates `repeat_config`; never
    calling it leaves the field absent (`None`, not `{}`) — migration 044's
    stated reason for the column having no default, already load-bearing and
    tested for `loop.phases(..., repeat_config=...)`; this proves the new
    `.repeat()` chain method preserves the same distinction for `dag()`.
    """

    def test_repeat_populates_repeat_config(self):
        @loop(name="repeating", description="")
        def repeating():
            return loop.dag(agent("coder@1")).repeat(max_cycles=5)

        payload = repeating.to_dict()

        assert payload["repeat_config"] == {"max_cycles": 5}

    def test_repeat_accepts_a_slot_placeholder_like_the_live_wire_format(self):
        """Matches the syntax already live in loop_template_versions.cycle_config
        (factory/loop_templates/standard_sdlc.py's
        repeat_config={"max_cycles": "${max_cycles}"}) rather than inventing
        a second one."""
        @loop(name="repeating", description="")
        def repeating():
            return loop.dag(agent("coder@1")).repeat(max_cycles="${max_cycles}")

        payload = repeating.to_dict()

        assert payload["repeat_config"] == {"max_cycles": "${max_cycles}"}

    def test_repeat_never_called_leaves_repeat_config_absent(self):
        @loop(name="once", description="")
        def once():
            return loop.dag(agent("coder@1"))

        payload = once.to_dict()

        assert "repeat_config" not in payload

    def test_repeat_with_no_arguments_raises(self):
        with pytest.raises(ValueError, match="repeat"):
            loop.dag(agent("coder@1")).repeat()


class TestOutputsChainMethod:
    """Task C3: `.outputs("branch", "pr_url")` records the declared output
    names on the definition payload. Validating each name against the
    `state_fields` registry happens at PUBLISH time in context-service (the
    DSL has no database access) — see context-service's test coverage for
    that half; this only proves the DSL-side authoring surface and payload
    shape.
    """

    def test_outputs_populate_the_payload(self):
        @loop(name="standard_sdlc", description="")
        def standard_sdlc():
            return loop.dag(agent("coder@1"), action("pr@1")).outputs("branch", "pr_url")

        payload = standard_sdlc.to_dict()

        assert payload["outputs"] == ["branch", "pr_url"]

    def test_outputs_never_called_leaves_the_list_empty(self):
        @loop(name="standard_sdlc", description="")
        def standard_sdlc():
            return loop.dag(agent("coder@1"), action("pr@1"))

        payload = standard_sdlc.to_dict()

        assert payload["outputs"] == []

    def test_outputs_with_no_names_raises(self):
        with pytest.raises(ValueError, match="outputs"):
            loop.dag(agent("coder@1")).outputs()

    def test_outputs_rejects_a_blank_name(self):
        with pytest.raises(ValueError, match="outputs"):
            loop.dag(agent("coder@1")).outputs("")
