"""Pure helpers that prepare a node's state and shape its step record for the cycle walker."""

from __future__ import annotations

from factory.engine_launch import engine_launch_evidence
from factory.role_usage import usage_evidence
from factory.state import FactoryState


def _inject_catalog_model(state: FactoryState, config: dict) -> FactoryState:
    model = config.get("model")
    provider_id = config.get("provider_id")
    if not model and not provider_id:
        return state
    updates = {k: v for k, v in {"catalog_model": model, "catalog_provider_id": provider_id}.items() if v is not None}
    return state.model_copy(update=updates)


def _inject_node_params(state: FactoryState, config: dict) -> FactoryState:
    params = config.get("params")
    if not params:
        return state
    ctx = dict(state.lifecycle_context or {})
    ctx["params"] = params
    return state.model_copy(update={"lifecycle_context": ctx})


def _inject_run_id(state: FactoryState, run_id: str) -> FactoryState:
    """Nodes that report back to the orchestrator (ask_for_help) must name the run executing them."""
    if state.lifecycle_context is None:
        return state  # nodes with no params and no lifecycle context never read the run id
    ctx = dict(state.lifecycle_context)
    ctx["run_id"] = run_id
    return state.model_copy(update={"lifecycle_context": ctx})


def _pop_step_evidence(
    patch: dict | None, usage: dict[str, int] | None = None, launch: dict | None = None,
) -> dict | None:
    explicit = patch.pop("step_evidence", None) if isinstance(patch, dict) else None
    usage_ev = {**(usage_evidence(usage) or {}), **(engine_launch_evidence(launch) or {})} or None
    if not usage_ev:
        return explicit
    return {**usage_ev, **(explicit or {})}


def _compose_step_metadata(
    binding: dict | None, evidence: dict | None, *, trace_id: str | None = None,
) -> dict | None:
    clean_trace = trace_id.strip() if isinstance(trace_id, str) and trace_id.strip() else None
    if not binding and not evidence and not clean_trace:
        return binding
    collisions = sorted(set(binding or {}) & set(evidence or {}))
    if collisions:
        raise ValueError(
            "step_evidence collides with resolved model binding key(s): %s" % ", ".join(collisions)
        )
    merged = {**(binding or {}), **(evidence or {})}
    if clean_trace:
        merged["trace_id"] = clean_trace
    return merged
