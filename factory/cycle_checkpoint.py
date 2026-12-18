"""Cycle session state, checkpoint payloads, and Redis telemetry publishing."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from factory.cycle_input import LoopCycleInput
from factory.pipeline.graph import PipelineGraph
from factory.pipeline.step_policy import _resolve_edge_context
from factory.publisher import RunPublisher
from factory.state import FactoryState

logger = logging.getLogger(__name__)


@dataclass
class CycleSession:
    api: object
    claim: dict
    inp: LoopCycleInput
    graph: PipelineGraph
    nodes_by_id: dict[str, dict]
    declared_outputs: list[str]
    state: FactoryState
    gate_decision: dict | None = None
    dropped_events: int = 0
    agent_output: list[str] = field(default_factory=list)
    node_counts: dict[str, int] = field(default_factory=dict)
    sandbox_cleaned: bool = False


def _opt_str(mapping: dict, key: str) -> str | None:
    val = mapping.get(key)
    return val if isinstance(val, str) else None


def claim_to_cycle_input(claim: dict) -> LoopCycleInput:
    """Adapt a ClaimedCycleResponse payload into LoopCycleInput."""
    pin = claim.get("pin") or {}
    bound = pin.get("bound_params") or {}
    loop_info = pin.get("loop") or {}
    return LoopCycleInput(
        RunId=str(claim["run_id"]),
        PinId=str(claim["pin_id"]),
        ContentHash=str(claim.get("pin_content_hash", "")),
        CycleNumber=int(claim["cycle_number"]),
        Closure=dict(pin.get("closure") or {}),
        Carry=dict(claim.get("carry") or {}),
        TaskId=str(claim["task_id"]) if claim.get("task_id") else None,
        Repo=str(claim.get("repo") or ""),
        RepoUrl=claim.get("repo_url"),
        Description=str(claim.get("description") or ""),
        ProjectId=str(claim["project_id"]) if claim.get("project_id") else None,
        SourceBranch=claim.get("source_branch"),
        Stack=_opt_str(bound, "stack"),
        EnvName=str(bound.get("env_name") or ""),
        ExecutionTrust=str(bound.get("execution_trust") or "trusted"),
        GithubIssueNumber=claim.get("github_issue_number"),
        JiraIssueKey=claim.get("jira_issue_key"),
        ResetToSha=bound.get("reset_to_sha"),
        ResumeNodeId=claim.get("resume_node_id"),
        StateJson=dict(claim.get("state_json") or {}),
        LoopName=str(loop_info.get("name") or ""),
        BoundParams=dict(bound),
        SandboxMode=_opt_str(bound, "sandbox_mode"),
    )


def serializable_state(state: FactoryState) -> dict:
    """Serialize FactoryState for checkpoint persistence without ephemeral container/workspace paths."""
    dumped = state.model_dump(mode="json")
    for ephemeral in ("container_id", "workspace", "engine_toolchains", "provider_env"):
        dumped.pop(ephemeral, None)
    return dumped


def declared_outputs(state: FactoryState, names: list[str]) -> dict:
    """Extract non-null declared outputs for cycle completion."""
    dumped = state.model_dump(mode="json")
    return {name: dumped[name] for name in names if dumped.get(name) is not None}


def gate_decision_patch(decision: dict) -> dict:
    """Translate a persisted gate_decision object into a FactoryState patch."""
    if decision.get("approved"):
        return {"gate_passed": True, "approved_by_person": True}
    reason = str(decision.get("reason") or "No reason given")
    return {"gate_passed": False, "approved_by_person": False, "feedback_reason": reason, "error": f"Gate rejected: {reason}"}


def make_publisher(run_id: str, task_id: str | None) -> RunPublisher | None:
    """Build a best-effort RunPublisher; returns None if Redis is unavailable."""
    try:
        pub = RunPublisher(run_id=run_id, task_id=task_id)
    except (RuntimeError, OSError) as exc:
        logger.warning("Publisher unavailable for run %s: %s", run_id, exc)
        return None
    return pub if pub.is_connected else None


def publish_node_started(run_id: str, task_id: str | None, node_id: str, attempt: int) -> int:
    pub = make_publisher(run_id, task_id)
    if not pub:
        return 0
    pub.node_started(node_id, attempt=attempt)
    return pub.dropped_events


def publish_node_completed(
    graph: PipelineGraph, run_id: str, task_id: str | None, current: str, nxt: str,
) -> int:
    pub = make_publisher(run_id, task_id)
    if not pub:
        return 0
    cond, style = _resolve_edge_context(graph, current, nxt)
    pub.node_completed(current, next_node=nxt, edge_condition=cond, edge_style=style)
    return pub.dropped_events


def publish_gate_waiting(state: FactoryState, run_id: str, task_id: str | None) -> int:
    pub = make_publisher(run_id, task_id)
    if not pub:
        return 0
    pub.gate_waiting(
        classification=state.get("pr_classification"),
        risk_score=state.get("pr_risk_score", 0.0),
        risk_reasons=state.get("pr_risk_reasons") or [],
        pr_url=state.get("pr_url"),
    )
    return pub.dropped_events


def build_checkpoint_payload(
    *, lease_token: str, node_id: str, node_status: str, output: str | None,
    started_at: str, completed_at: str, commit_sha: str | None, metadata: dict | None,
    next_node_id: str | None, state: FactoryState,
) -> dict:
    """Construct the JSON body for POST /api/worker/cycles/{run_id}/{cycle}/checkpoint."""
    return {
        "lease_token": lease_token,
        "node_id": node_id,
        "node_status": node_status,
        "output": output,
        "started_at": started_at,
        "completed_at": completed_at,
        "commit_sha": commit_sha,
        "metadata": metadata,
        "next_node_id": next_node_id,
        "state_json": serializable_state(state),
        "pr_url": state.pr_url,
    }


def build_suspend_payload(session: CycleSession, gate_node_id: str, waiting: FactoryState, gate: str) -> dict:
    """`waiting` is the state at the gate itself, which inside a nested loop is not the run's own."""
    return {
        "lease_token": str(session.claim["lease_token"]),
        "gate_node_id": gate_node_id,
        "state_json": serializable_state(session.state),
        "pr_url": waiting.pr_url,
        "message": _what_is_being_approved(gate, waiting),
    }


def _what_is_being_approved(gate: str, waiting: FactoryState) -> str:
    """Without a pull request to open, the agent's summary is all the approver has to judge."""
    summary = (waiting.agent_report or {}).get("summary")
    if summary and not waiting.pr_url:
        return f"Waiting at gate {gate}: {summary}"
    return f"Waiting at gate {gate} (classification={waiting.pr_classification or 'pending'})"


def build_setup_failure_payload(lease_token: str, terminal_node: str | None, error: str) -> dict:
    """Payload for failing a cycle immediately when pre-walk setup cannot proceed."""
    return {
        "lease_token": lease_token,
        "outcome": "failed",
        "error": error,
        "failure_reason": {"error": error},
        "terminal_node": terminal_node,
        "outputs": {},
        "agent_output": None,
        "pr_url": None,
        "dropped_events": 0,
    }


def build_complete_payload(
    session: CycleSession, outcome: str, terminal_node: str | None, error: str | None = None,
) -> dict:
    err = error if error is not None else session.state.get("error")
    return {
        "lease_token": str(session.claim["lease_token"]),
        "outcome": outcome,
        "error": err,
        "failure_reason": {"error": err} if outcome == "failed" and err else None,
        "terminal_node": terminal_node,
        "outputs": declared_outputs(session.state, session.declared_outputs),
        "agent_output": "\n".join(session.agent_output) if session.agent_output else None,
        "pr_url": session.state.pr_url,
        "dropped_events": session.dropped_events,
    }
