"""Triage a ticket: read the ticket and the code, then a human decision on scope."""

from __future__ import annotations

from factory_sdk.dsl import ALWAYS, action, agent, all_of, build_graph, gate, loop, when

VERSION = 3
TITLE = "Triage a ticket"


@loop(
    name="triage_ticket",
    description=(
        "Read a ticket and the repository without changing anything, then ask a person to confirm the scope. "
        "Use when a new ticket needs its scope understood before any code is written. "
        "Do not use when the work is already scoped; use build_feature."
    ),
    execution_mode="observer",
)
def triage_ticket():
    triager = agent("ticket_triager@1")
    scope_approval = gate("wait_for_approval@1")
    help_request = action("ask_for_help@1")

    return build_graph(
        entry=triager.id,
        nodes=[triager, scope_approval, help_request],
        edges=[
            (triager.id, scope_approval.id, when("error", "is_null")),
            (triager.id, help_request.id, when("error", "is_not_null")),
            (scope_approval.id, "END", all_of(when("error", "is_null"), when("gate_passed", "eq", True))),
            (scope_approval.id, help_request.id, when("error", "is_not_null")),
            (help_request.id, "END", ALWAYS),
        ],
    ).outputs("agent_report", "gate_passed", "error")
