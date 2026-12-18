"""Watch service health: probe the health URL and ask for help unless it is healthy."""

from __future__ import annotations

from factory_sdk.dsl import ALWAYS, action, all_of, build_graph, loop, when

VERSION = 1
TITLE = "Watch service health"


@loop(
    name="watch_health",
    description=(
        "Check a service's health URL and ask a person for help when it is unhealthy or cannot be checked. "
        "Use when a running service needs a periodic health check. "
        "Do not use to deploy or repair a service; use run_github_deploy."
    ),
    execution_mode="observer",
)
def watch_health():
    probe = action("check_health_url@1", params={"url": "${prod_health_url}"})
    help_request = action("ask_for_help@1")

    # A check that fails or cannot run also sets error; asserting it here keeps both
    # routes on the failure side of the graph, so the help request is a recovery sink.
    return build_graph(
        entry=probe.id,
        nodes=[probe, help_request],
        edges=[
            (probe.id, help_request.id, all_of(when("check_outcome", "eq", "could_not_run"), when("error", "is_not_null"))),
            (probe.id, help_request.id, all_of(when("check_outcome", "eq", "failed"), when("error", "is_not_null"))),
            (probe.id, "END", all_of(when("check_outcome", "eq", "passed"), when("error", "is_null"))),
            (help_request.id, "END", ALWAYS),
        ],
    ).outputs("error")
