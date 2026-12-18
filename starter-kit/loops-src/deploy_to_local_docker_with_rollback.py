"""Deploy to local Docker: build, deploy, check health, and roll back and open an issue on failure."""

from __future__ import annotations

from factory_sdk.dsl import ALWAYS, action, all_of, build_graph, loop, when

VERSION = 1
TITLE = "Deploy to local Docker with rollback"


@loop(
    name="deploy_to_local_docker_with_rollback",
    description=(
        "Build an image, deploy it with Docker Compose on this machine, check health, and roll back on failure. "
        "Use when an app should run on the local Docker host. "
        "Do not use for a remote server; use deploy_over_ssh_with_rollback."
    ),
)
def deploy_to_local_docker_with_rollback():
    build = action(
        "build_docker_image@2",
        params={"image": "factory/local-app", "registry": "localhost:5500", "context_path": "."},
    )
    deploy = action(
        "deploy_to_local_docker@1",
        params={
            "url": "http://localhost:18080",
            "compose_path": "/var/factory/deploys/local-app/docker-compose.yml",
            "compose_template": (
                "services:\n  app:\n    image: {artifact_ref}\n    restart: unless-stopped\n"
                "    ports:\n      - \"18080:8080\"\n"
            ),
        },
    )
    probe = action("check_health_url@1", params={"url": "http://localhost:18080/health", "timeout_seconds": 30})
    rollback = action(
        "rollback_local_docker@1",
        params={"compose_path": "/var/factory/deploys/local-app/docker-compose.yml"},
    )
    issue = action(
        "open_issue@1",
        params={
            "repo": "factory/local-app",
            "title": "deploy_to_local_docker_with_rollback failed",
            "labels": ["lifecycle-failure", "deploy", "localhost"],
        },
    )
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
