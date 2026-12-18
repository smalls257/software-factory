"""Run a GitHub deploy: get approval first, then start the workflow, wait for it, and check health."""

from __future__ import annotations

from factory_sdk.dsl import ALWAYS, action, all_of, build_graph, gate, loop, when

VERSION = 2
TITLE = "Run a GitHub deploy"


@loop(
    name="run_github_deploy",
    description=(
        "Wait for approval, start a GitHub Actions deploy workflow, wait for it to finish, and check the service's health. "
        "Use when a release should go out through a GitHub workflow after a person approves it. "
        "Do not use to deploy to a single host without GitHub; use deploy_over_ssh_with_rollback."
    ),
    execution_mode="observer",
)
def run_github_deploy():
    approval = gate("wait_for_approval@1")
    start = action("start_github_workflow@1", params={"workflow": "${deploy_workflow}"})
    wait = action("wait_for_github_workflow@1")
    probe = action("check_health_url@1", params={"url": "${prod_health_url}"})
    help_request = action("ask_for_help@1")

    # Approval comes first: an approval asked for after the workflow starts cannot stop anything.
    return build_graph(
        entry=approval.id,
        nodes=[approval, start, wait, probe, help_request],
        edges=[
            (approval.id, start.id, all_of(when("error", "is_null"), when("gate_passed", "eq", True))),
            (approval.id, help_request.id, when("error", "is_not_null")),
            (start.id, wait.id, when("error", "is_null")),
            (start.id, help_request.id, when("error", "is_not_null")),
            (wait.id, probe.id, when("error", "is_null")),
            (wait.id, help_request.id, when("error", "is_not_null")),
            (probe.id, help_request.id, all_of(when("check_outcome", "eq", "could_not_run"), when("error", "is_not_null"))),
            (probe.id, help_request.id, all_of(when("check_outcome", "eq", "failed"), when("error", "is_not_null"))),
            (probe.id, "END", all_of(when("check_outcome", "eq", "passed"), when("error", "is_null"))),
            (help_request.id, "END", ALWAYS),
        ],
    ).outputs("gate_passed", "error")
