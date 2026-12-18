"""Deliver a feature: discovery, build, deploy and observe, each phase running a child loop."""

from __future__ import annotations

from factory_sdk.dsl import loop, phase, phase_gate, slot

VERSION = 10
TITLE = "Deliver a feature"


@loop(
    name="deliver_feature",
    description=(
        "Take a feature through discovery, build, deploy and observe, one child loop per phase. "
        "The build phase reviews and merges the pull request; if the repository still requires a human review, the run ends there with that outcome and does not deploy. A phase that fails stops the run. "
        "Use when one run should carry a feature from ticket to production. "
        "Do not use for a single step; run that step's own loop."
    ),
)
def deliver_feature():
    slots = [
        slot(
            "stack",
            type="enum",
            default="dotnet",
            choices=["dotnet", "python", "typescript", "go"],
            description="Target project build and test stack",
        ),
        slot(
            "discovery_loop",
            type="lifecycle_ref",
            default="triage_ticket@3",
            description="Child loop for discovery and ticket triage",
        ),
        slot(
            "build_loop",
            type="lifecycle_ref",
            default="build_feature@8",
            description="Child loop for implementation and pull request creation",
        ),
        slot(
            "deploy_loop",
            type="lifecycle_ref",
            default="run_github_deploy@2",
            description="Child loop for gated CI/CD deployment",
        ),
        slot(
            "observe_loop",
            type="lifecycle_ref",
            default="watch_health@1",
            description="Child loop for read-only post-deploy production observation",
        ),
    ]
    return loop.phases(
        phase(
            "discovery",
            type="discovery",
            name="1. Discovery",
            lifecycles=["${discovery_loop}"],
            gate=phase_gate.all_tasks_completed(),
        ),
        phase(
            "build",
            type="build",
            name="2. Build",
            lifecycles=["${build_loop}"],
            # A pull request left open for a required human review must not be deployed.
            gate=phase_gate.pull_request_merged(),
        ),
        phase(
            "deploy",
            type="deploy",
            name="3. Deploy",
            environment="production",
            lifecycles=["${deploy_loop}"],
            gate=phase_gate.deploy_healthy(),
        ),
        phase(
            "observe",
            type="observe",
            name="4. Observe",
            environment="production",
            lifecycles=["${observe_loop}"],
            gate=phase_gate.deploy_healthy(),
        ),
        slots=slots,
    ).outputs("branch", "pr_url", "pr_merged", "pr_outcome", "gate_passed", "error")
