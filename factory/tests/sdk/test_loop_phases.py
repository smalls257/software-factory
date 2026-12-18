"""Tests for `loop.phases(...)` — the composition-core slice 3 task B fold-in
of `@loop_template` into `@loop` (D3 rename). See
`factory_sdk.dsl.loop.PhaseGraphExpr`'s docstring for the disagreements
between the two graph models this merge surfaced.

`change_summary` is intentionally NOT asserted here (unlike the pre-merge
`@loop_template` test): `LoopDefinition` (context-service's wire model) has
no such field, so it has no home post-merge and is dropped — recorded in
the task report, not silently re-invented as a client-side-only field that
would never reach the server.
"""

import pytest

from factory_sdk.dsl.loop import loop
from factory_sdk.dsl.phase import gate, phase, slot


def test_decorator_emits_payload():
    @loop(name="standard-sdlc", description="full SDLC")
    def t():
        return loop.phases(
            phase("develop", type="develop",
                  lifecycles=["${env}"],
                  gate=gate.all_tasks_completed()),
            slots=[
                slot("env", type="env", default="staging"),
                slot("max_cycles", type="int", default=10),
            ],
            repeat_config={"max_cycles": "${max_cycles}"},
        )

    payload = t.to_dict()
    assert payload["name"] == "standard-sdlc"
    assert payload["graph"]["phases"][0]["lifecycles"] == [{"ref": "${env}"}]
    assert payload["params"][0] == {
        "name": "env", "type": "env", "default": "staging",
        "description": "", "choices": None,
    }
    assert payload["repeat_config"] == {"max_cycles": "${max_cycles}"}


def test_decorator_requires_at_least_one_phase():
    with pytest.raises(ValueError, match="at least one phase"):
        loop.phases()


def test_phases_without_slots_or_repeat_config_omits_them():
    @loop(name="minimal")
    def t():
        return loop.phases(phase("develop", type="develop"))

    payload = t.to_dict()
    assert payload["params"] == []
    assert "repeat_config" not in payload


def test_loop_still_accepts_dag_graphs_unchanged():
    """`loop.phases()` is an addition, not a replacement — `loop.dag()`'s
    existing behaviour (composition-core slice 3, Phase A) must be untouched.
    """
    from factory_sdk.dsl.loop import agent

    @loop(name="two-node")
    def t():
        return loop.dag(agent("coder@1"), agent("reviewer@1"))

    payload = t.to_dict()
    assert payload["graph"]["entry_node"] == "agent:coder@1"
    assert "phases" not in payload["graph"]
