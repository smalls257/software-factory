"""Best-effort Langfuse trace lifecycle helpers for cycle runs."""

from __future__ import annotations

import logging
import time

from factory.state import FactoryState, RunStatus

logger = logging.getLogger(__name__)


def langfuse_trace_tags(repo: str, loop_name: str = "") -> list[str]:
    """Build trace tags for a cycle run."""
    repo_name = (repo or "").split("/")[-1]
    if loop_name:
        return [f"loop:{loop_name}", f"repo:{repo_name}"]
    return [f"repo:{repo_name}"]


def _start_langfuse_trace(
    *,
    run_id: str,
    task_id: str | None,
    description: str,
    repo: str,
    loop_name: str,
    github_issue: int | None,
    langfuse,
) -> tuple[str, str, str]:
    from langfuse import propagate_attributes
    from factory.observability import extract_traceparent

    session_id = task_id or run_id
    tags = langfuse_trace_tags(repo, loop_name)
    with propagate_attributes(session_id=session_id, tags=tags):
        with langfuse.start_as_current_observation(
            name="factory-run",
            as_type="agent",
            input={"task": description, "repo": repo, "task_id": task_id},
            metadata={
                "run_id": run_id,
                "task_id": task_id,
                "loop": loop_name,
                "github_issue": github_issue,
            },
        ):
            traceparent = extract_traceparent()
            trace_id = langfuse.get_current_trace_id()
    return trace_id, traceparent, session_id


def attach_run_trace(
    *,
    run_id: str,
    task_id: str | None,
    description: str,
    repo: str,
    loop_name: str,
    github_issue: int | None,
    state: FactoryState,
) -> FactoryState:
    """Create a root Langfuse trace for the run, best-effort."""
    from factory.observability import get_client

    langfuse = get_client()
    if not langfuse:
        return state
    try:
        trace_id, traceparent, session_id = _start_langfuse_trace(
            run_id=run_id,
            task_id=task_id,
            description=description,
            repo=repo,
            loop_name=loop_name,
            github_issue=github_issue,
            langfuse=langfuse,
        )
    except (RuntimeError, ValueError, OSError):
        logger.debug("Langfuse trace init failed (non-critical)", exc_info=True)
        return state
    return state.model_copy(
        update={"trace_id": trace_id, "otel_traceparent": traceparent, "session_id": session_id}
    )


def record_span_output(lf, patch: dict | None) -> None:
    """Attach node output patch to the current Langfuse span, best-effort."""
    if not (lf and patch):
        return
    try:
        lf.update_current_span(output=patch)
    except (RuntimeError, ValueError, OSError) as exc:
        logger.warning(
            "Langfuse span export failed; run continues",
            extra={"error_type": type(exc).__name__},
        )


def finalize_cycle_observability(state: FactoryState, outcome: str) -> FactoryState:
    """Update terminal status/duration and finalize Langfuse trace best-effort."""
    from factory import observability

    final_status = RunStatus.COMPLETED if outcome == "ok" else RunStatus.FAILED
    duration_ms = state.total_duration_ms
    if duration_ms <= 0 and state.start_ms > 0:
        now_ms = time.monotonic_ns() // 1_000_000
        duration_ms = max(0, now_ms - state.start_ms)
    finalized = state.model_copy(
        update={"status": final_status, "total_duration_ms": duration_ms}
    )
    try:
        with observability.restore_trace_context(finalized.otel_traceparent):
            observability.finalize_trace(finalized)
    except (RuntimeError, ValueError, OSError):
        logger.debug("Langfuse trace finalize failed (non-critical)", exc_info=True)
    return finalized


def flush_observability() -> None:
    """Flush pending Langfuse events at cycle teardown, best-effort."""
    from factory.observability import get_client

    client = get_client()
    if not client:
        return
    try:
        client.flush()
    except (RuntimeError, ValueError, OSError):
        logger.debug("Langfuse flush failed (non-critical)")
