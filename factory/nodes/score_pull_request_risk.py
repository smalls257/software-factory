"""PR classification node — two-layer risk analysis.

Layer 1 (deterministic): file patterns, diff size, directory spread, review findings.
Layer 2 (LLM): semantic analysis for business logic changes that structural rules miss.

If Layer 1 triggers escalation → skip Layer 2.
If Layer 1 passes → run Layer 2 LLM check (if semantic_review.enabled).
"""

from __future__ import annotations

import logging
from typing import Any

from factory.action_descriptor import ActionDescriptor
from factory.cycle_provider_env import NonRetryableCycleError
from factory.engines.node_launch import run_toolchain
from factory.github_app import get_installation_token
from factory.secrets.node_env import resolved_layer
from factory.agent_backend import process_backend_is_cli
from factory.engines.selection import engine_from_environment
from factory.merge_policy import (
    InvalidMergePolicyError,
    POLICY_FILE,
    parse_merge_policy,
)
from factory.nodes._shared import build_role_env, require_model_config, timed
from factory.nodes.pull_request_trusted_facts import GitHubPullRequestFacts, PullRequestFactsUnavailable
from factory.nodes.pull_request_escalations import (
    human_review_for_invalid_policy, human_review_for_unreadable_pull_request,
)
from factory.nodes.pull_request_verdict import _verdict_patch
from factory.nodes.pull_request_risk_comments import post_human_review_comment
from factory.nodes.pull_request_structural_rules import (
    _check_auto_merge_blockers, _check_escalate_triggers,
)
from factory.observability import observe_span
from factory.provider_binding import role_engine_env
from factory.role_runner import AgentExecutionError, RoleOutputInvalid, run_role_with_schema
from factory.result import Err, Ok
from factory.schemas.pull_request_risk_output import PullRequestRiskOutput
from factory.state import FactoryState

logger = logging.getLogger(__name__)

ACTION = ActionDescriptor(
    name="score_pull_request_risk",
    version=1,
    title="Score pull request risk",
    description=(
        "Scores how risky a pull request is from the lines changed, file types and diff patterns, then routes it to auto-merge or human review. Use when a pull request is open and the loop must choose between merging and asking a person. Do not use to merge it (merge_pull_request does that) or to wait for a person (wait_for_approval does that)."
    ),
    node_type="evaluator",
    entry="score_pull_request_risk_node",
    reads=(),
    writes=("pr_classification", "pr_risk_score", "pr_risk_reasons", "lines_changed"),
    tags=("pipeline", "standard"),
    operation_summary="Scores the PR risk from 0.0-1.0 based on lines changed, file types, and diff patterns. Routes to merge_pull_request (trivial) or wait_for_approval (needs review).",
)


def score_pull_request_risk_node(state: FactoryState) -> dict[str, Any]:
    with observe_span("score_pull_request_risk", "span"), timed("score_pull_request_risk"):
        try:
            return _score_at_pinned_head(state)
        except InvalidMergePolicyError as exc:
            return human_review_for_invalid_policy(exc)
        except PullRequestFactsUnavailable as exc:
            return human_review_for_unreadable_pull_request(exc)


def _score_at_pinned_head(state: FactoryState) -> dict[str, Any]:
    # Read before scoring: a push after this point makes the pinned merge fail, never the reverse.
    head_sha = _facts_source(state).head_sha()
    return {**_classify_impl(state), "pr_scored_head_sha": head_sha}


def _classify_impl(state: FactoryState) -> dict[str, Any]:
    policy, changed, lines_changed, full_diff, findings = _gather_classify_context(state)

    escalate_reasons = _check_escalate_triggers(policy, changed, lines_changed, findings)
    if escalate_reasons:
        risk_score = min(1.0, 0.5 + 0.1 * len(escalate_reasons))
        logger.info("score_pull_request_risk: ESCALATE (deterministic) — %s", escalate_reasons)
        return _escalate(state, reasons=escalate_reasons, risk_score=risk_score, lines_changed=lines_changed)

    auto_merge_blocked = _check_auto_merge_blockers(policy, changed, lines_changed)
    if auto_merge_blocked:
        risk_score = min(0.8, 0.4 + 0.05 * len(auto_merge_blocked))
        logger.info("score_pull_request_risk: ESCALATE (auto-merge blocked) — %s", auto_merge_blocked)
        return _escalate(state, reasons=auto_merge_blocked, risk_score=risk_score, lines_changed=lines_changed)

    semantic_reason = _semantic_escalation_reason(policy, full_diff, state)
    if semantic_reason:
        logger.info("score_pull_request_risk: ESCALATE (semantic) — %s", semantic_reason)
        return _escalate(state, reasons=[f"[Semantic] {semantic_reason}"], risk_score=0.7, lines_changed=lines_changed)

    logger.info("score_pull_request_risk: AUTO_MERGE — %d files, %d lines", len(changed), lines_changed)
    return _verdict_patch("auto_merge", 0.1, ["All checks passed"], lines_changed)


def _facts_source(state: FactoryState) -> GitHubPullRequestFacts:
    """GitHub's view of this run's pull request, read with the worker's own token."""
    repo, pr_number = state.get("repo"), state.get("pr_number")
    if not (repo and pr_number):
        raise PullRequestFactsUnavailable("the run has no pull request to read from GitHub")
    try:
        return GitHubPullRequestFacts(repo, pr_number, get_installation_token())
    except (OSError, ValueError, RuntimeError) as exc:
        raise PullRequestFactsUnavailable(f"no GitHub token: {exc}") from exc


def _gather_classify_context(state: FactoryState) -> tuple:
    """Returns (policy, changed_files, lines_changed, full_diff, findings), none of it from the sandbox."""
    source = _facts_source(state)
    policy_override = state.get("compiled_context", {}).get("merge_policy") if state.get("compiled_context") else None
    policy = parse_merge_policy(source.base_policy_text(), POLICY_FILE, policy_override)
    changed = source.changed_files()
    full_diff = source.full_diff(policy.semantic_review.max_diff_chars)
    logger.info("score_pull_request_risk: %d files, %d lines changed", len(changed.paths), changed.lines_changed)
    return policy, changed.paths, changed.lines_changed, full_diff, state.get("review_findings") or []


def _semantic_escalation_reason(policy, full_diff: str, state: FactoryState) -> str | None:
    """Returns the escalation reason string if LLM finds significant changes, else None."""
    if not (policy.semantic_review.enabled and full_diff):
        return None
    hints = policy.semantic_review.escalation_hints
    hints_text = "\n".join(f"- {h}" for h in hints) if hints else ""
    workspace = state["workspace"]
    container_id = state.get("container_id")
    # state["env"] is not a FactoryState field, so reading it always yielded {}
    # and the classifier ran with no provider credentials — the run died with
    # "OPENAI_API_KEY missing from agent env" AFTER the PR had been created.
    # build_role_env is how every other agent-calling node assembles this.
    env = _risk_scorer_env(state)
    require_model_config(env, "pull_request_risk_scorer")
    try:
        result = run_role_with_schema(
            "pull_request_risk_scorer",
            {"diff": full_diff, "hints": hints_text},
            PullRequestRiskOutput,
            workspace=workspace,
            env=env,
            container_id=container_id,
            toolchain=_risk_scorer_toolchain(state, env),
        )
    except (RoleOutputInvalid, AgentExecutionError) as exc:
        # Fail closed: classifier error escalates rather than auto-merging.
        logger.warning("score_pull_request_risk: semantic classifier failed — %s", exc)
        return f"classifier_error: {exc}"
    if result.significant:
        return result.reason or "Semantically significant change detected"
    return None


def _risk_scorer_toolchain(state: FactoryState, env: dict[str, str]):
    """The sandbox toolchain of the engine the scorer will run on; a local run has no sandbox to describe."""
    if not state.get("container_id"):
        return None
    return run_toolchain(state, engine_from_environment(env, process_backend_is_cli))


def _risk_scorer_env(state: FactoryState) -> dict[str, str]:
    """The scorer's env on the run's own engine: the sandbox holds only that engine's toolchain, so
    the ambient choice launched pi inside a Codespace and crashed the run (live run 2026-12-16)."""
    env = build_role_env("pull_request_risk_scorer", state)
    engine = state.get("run_engine")
    if not engine:
        return env
    match role_engine_env("pull_request_risk_scorer", engine):
        case Ok(engine_vars):
            return {**env, **resolved_layer(engine_vars, "role:pull_request_risk_scorer")}
        case Err(error):
            raise NonRetryableCycleError(f"the risk scorer cannot run on this run's engine: {error}")


def _escalate(
    state: FactoryState,
    *,
    reasons: list[str],
    risk_score: float,
    lines_changed: int,
) -> dict[str, Any]:
    """Package the state patch for a "needs human review" decision and notify on the PR."""
    post_human_review_comment(state, reasons=reasons, risk_score=risk_score)
    return _verdict_patch("needs_human_review", risk_score, reasons, lines_changed)
