"""Deploy over SSH: build, deploy, check health, and roll back and open an issue on failure."""

from __future__ import annotations

from factory_sdk.dsl import ALWAYS, action, all_of, build_graph, loop, when

VERSION = 1
TITLE = "Deploy over SSH with rollback"


@loop(
    name="deploy_over_ssh_with_rollback",
    description=(
        "Build an image, deploy it with Docker Compose on a remote host over SSH, check health, and roll back on failure. "
        "Use when an app should run on a remote server you can reach over SSH. "
        "Do not use for this machine's Docker; use deploy_to_local_docker_with_rollback."
    ),
)
def deploy_over_ssh_with_rollback():
    build = action("build_docker_image@2")
    deploy = action("deploy_over_ssh@1")
    probe = action("check_health_url@1")
    rollback = action("rollback_over_ssh@1")
    issue = action("open_issue@1")
    help_request = action("ask_for_help@1")

    return build_graph(
        entry=build.id,
        nodes=[build, deploy, probe, rollback, issue, help_request],
        edges=[
            (build.id, deploy.id, when("error", "is_null")),
            (build.id, issue.id, when("error", "is_not_null")),
            (deploy.id, probe.id, when("error", "is_null")),
            (deploy.id, rollback.id, when("error", "is_not_null")),
            (probe.id, help_request.id, all_of(when("check_outcome", "eq", "could_not_run"), when("error", "is_not_null"))),
            (probe.id, rollback.id, all_of(when("check_outcome", "eq", "failed"), when("error", "is_not_null"))),
            (probe.id, "END", all_of(when("check_outcome", "eq", "passed"), when("error", "is_null"))),
            (rollback.id, issue.id, ALWAYS),
            (issue.id, "END", ALWAYS),
            (help_request.id, "END", ALWAYS),
        ],
    )
