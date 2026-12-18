"""Factory state definition — shared across all workflow nodes."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from factory.engines.types import EngineToolchain
from factory.state_records import GateCheck, GateResult, ReviewFinding

__all__ = ["FactoryState", "GateCheck", "GateResult", "ReviewFinding", "RunStatus"]


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class FactoryState(BaseModel):
    """Workflow state passed between all nodes.

    Behaves like a dict (supports state["key"] and state.get("key")) so that
    existing node code can access fields by string key without attribute syntax.
    """

    model_config = ConfigDict(validate_assignment=True)

    # Task input
    task: str = ""
    repo: str = ""
    workspace: str = ""
    branch: str = ""
    container_id: str | None = None
    # What this run's sandbox can run (design D7). Re-derived at setup on every cycle, so it is
    # kept out of checkpoints: a resumed run may land on a different image or host.
    # Node patches apply through model_copy, which skips validation, so a toolchain can come back as
    # its plain dict; both shapes are declared so serializing state does not warn on every cycle.
    engine_toolchains: dict[str, EngineToolchain | dict[str, Any]] = Field(default_factory=dict)
    # The one engine this run's pinned agents use (D1). Unpinned helpers that call a model, such as
    # the risk scorer, run on it too: the sandbox only carries the toolchain of that engine.
    run_engine: str | None = None
    # Project lifecycle identifier — required by no-repo intake blueprints whose
    # required_fields include "project_id" (see factory.blueprints.intake_tasking).
    # Populated from the lifecycle context by run_intake_blueprint before
    # validate_preconditions runs; defaults to None for repo-backed runs that
    # don't carry a project identifier on the state model itself.
    project_id: str | None = None

    # Which model/provider this run's node actually received, and which config
    # layer won. Written by build_role_env and lifted onto NodeActivityOutput by
    # execute_node — model columns otherwise exist only on definition-side tables,
    # so an operator editing the losing home gets a run that ignores it silently.
    resolved_model_binding: dict | None = None

    # Workflow tracking
    attempt: int = 1
    gate_passed: bool = False
    # Checks also set gate_passed, so only this field shows that a person said yes.
    approved_by_person: bool = False
    review_passed: bool = False
    error: str | None = None
    # Tracker #76: set only by a producer that has evidence for one of the four
    # named categories (factory/failure_category.py). Never a default — a site
    # with no evidence leaves this None rather than guessing, so an operator
    # reading it can trust that every non-null value was actually observed.
    error_category: str | None = None
    # Set only by the gate-policy runner when a fail_closed gate's own tooling
    # was unavailable (gate_policy.GateInfraUnavailable). Holds the cause;
    # PipelineGraph.resolve_next routes any such run to the graph's escalation
    # terminal so it reaches a human instead of the coder's feedback loop.
    gate_infra_failure: str | None = None
    review_findings: list[ReviewFinding] = Field(default_factory=list)
    review_summary: str | None = None
    pr_url: str | None = None
    pr_number: int | None = None
    last_commit_sha: str | None = None
    test_summary: str | None = None

    # Blueprint
    blueprint: str = ""
    # Model/provider resolved from the catalog node config. Set by execute_node
    # so the node's env build can prefer catalog over role-profile defaults.
    catalog_model: str | None = None
    catalog_provider_id: str | None = None

    # Provider credentials + model for THIS run, resolved by the orchestrator and
    # carried in state so no node reads them from process-global os.environ
    # (PH3 run-scoping). Keys like OPENAI_API_KEY / ANTHROPIC_API_KEY / PI_MODEL /
    # PI_PROVIDER / PI_BASE_URL.
    provider_env: dict[str, str] | None = None

    # Compiled context from context service (injected by runner.py via --context-file).
    # Contains keys: context_id, compiled_payload (memories, entities, …), metadata.
    # None when the context service is unavailable or not configured.
    compiled_context: dict | None = None

    # PR Classification
    pr_classification: str | None = None       # "auto_merge" or "needs_human_review"
    pr_risk_score: float = 0.0                 # 0.0-1.0 composite risk
    pr_risk_reasons: list[str] = Field(default_factory=list)
    lines_changed: int = 0
    # The commit that was scored; the merge is pinned to it so a later push cannot ride along.
    pr_scored_head_sha: str | None = None

    # Auto-merge result
    pr_merged: bool = False
    pr_merge_method: str | None = None         # "auto" or "human"
    pr_outcome: str | None = None              # "awaiting required human review" when the PR was left open for a person

    # Feedback loop (coder re-attempts after review/human rejection)
    feedback_reason: str | None = None
    feedback_iteration: int = 0
    max_feedback_iterations: int = 5

    # Gate check results (populated by gate nodes for dynamic PR rendering)
    gate_checks: list[GateCheck] = Field(default_factory=list)

    # Retry history
    gate_failures: list[GateResult] = Field(default_factory=list)

    # Quality analysis
    quality_passed: bool = False
    quality_attempt: int = 0
    quality_feedback: dict | None = None
    quality_results: dict | None = None

    # Starter-library check contract (factory/checks): outcome is passed | failed | could_not_run.
    stack: str | None = None
    check_outcome: str | None = None
    check_report: dict | None = None
    agent_report: dict | None = None  # the last agent's structured report (its submit tool's arguments)
    rework_count: int = 0
    rework_target: str | None = None  # which role request_rework sent the work to: code or tests

    # Lifecycle graph context — present when this run is a child of a lifecycle graph node.
    # Carries commit SHA, branch, env, and any state accumulated from prior nodes.
    lifecycle_context: dict | None = None

    # Set only while a step inside a nested loop waits for a person (factory/cycle_pause.py).
    nested_pause: dict | None = None

    # GitHub integration
    github_issue_number: int | None = None

    # Observability
    trace_id: str | None = None
    task_id: str | None = None
    session_id: str | None = None
    # W3C traceparent — serialized so cycle steps can rehydrate the OTel
    # context and have their spans land on the same Langfuse trace.
    otel_traceparent: str | None = None
    status: RunStatus = RunStatus.PENDING
    total_duration_ms: int = 0
    start_ms: int = 0

    # --- dict-style compatibility (keeps existing node code unchanged) ---

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def __setitem__(self, key: str, value: Any) -> None:
        setattr(self, key, value)

    def get(self, key: str, default: Any = None) -> Any:
        # A read of a key absent from the model is a phantom read (finding #13):
        # historically it returned a silent None and masked node-output bugs.
        # Warn loudly; keep returning the default so callers don't crash mid-run.
        if key not in type(self).model_fields:
            import logging
            logging.getLogger(__name__).warning(
                "FactoryState.get(%r): key is not a model field — phantom read returns default"
                " (trace_id=%s task_id=%s)", key, self.trace_id, self.task_id
            )
        return getattr(self, key, default)

    def keys(self) -> list[str]:
        """Support {**state} unpacking and dict(state)."""
        return list(type(self).model_fields.keys())
