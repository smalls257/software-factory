"""Turns a phased loop's phases into the edges the runner walks.

Violation prevented: Paper Tiger. Phases were stored in the pin but nothing routed between
them, so every phased run failed as soon as its first phase ended.
"""
from __future__ import annotations

NO_ERROR = {"field": "error", "op": "is_null"}
HAS_ERROR = {"field": "error", "op": "is_not_null"}
# A child loop reports failed work as `error`, so each of these gates asks the same question of the run.
_GATE_CONDITIONS = {
    "always_done": {"always": True},
    "all_tasks_completed": NO_ERROR,
    "no_critical_issues": NO_ERROR,
    "deploy_healthy": NO_ERROR,
    "pull_request_merged": {"and": [NO_ERROR, {"field": "pr_merged", "op": "eq", "value": True}]},
}
# A gate that can be unmet without any failure: the run ends here with its outcome instead of moving on.
_CLEAN_STOPS = {
    "pull_request_merged": {"and": [NO_ERROR, {"field": "pr_merged", "op": "neq", "value": True}]},
}


class UnroutablePhase(Exception):
    """A phase asks for something no runner does, so it must not be pinned as if it would happen."""


def phase_edges(phases: list[dict]) -> list[dict]:
    """Edges between the phases' loops, as refs, in the order the phases are written."""
    steps = [(ref, _gate_condition(phase)) for phase in phases for ref in _loops_of(phase)]
    _refuse_repeats([ref for ref, _ in steps])
    targets = [ref for ref, _ in steps[1:]] + ["END"]
    edges = []
    for (source, advance), target in zip(steps, targets):
        edges.append({"source": source, "target": target, "condition": advance})
        edges.append({"source": source, "target": "END", "condition": HAS_ERROR})
    return edges + _clean_stop_edges(phases)


def _loops_of(phase: dict) -> list[str]:
    if phase.get("on_failure"):
        raise UnroutablePhase(
            f"phase '{phase.get('id')}' returns to '{phase['on_failure']}' on failure, which the runner cannot do; "
            "remove on_failure and the run stops there instead"
        )
    refs = [entry["ref"] if isinstance(entry, dict) else entry for entry in phase.get("lifecycles") or []]
    if not refs:
        raise UnroutablePhase(f"phase '{phase.get('id')}' has no loop to run")
    return refs


def _clean_stop_edges(phases: list[dict]) -> list[dict]:
    stops = []
    for phase in phases:
        if (condition := _CLEAN_STOPS.get(_gate_kind(phase))) is not None:
            stops += [{"source": ref, "target": "END", "condition": condition} for ref in _loops_of(phase)]
    return stops


def _gate_kind(phase: dict) -> str:
    return (phase.get("gate_config") or {}).get("type", "all_tasks_completed")


def _gate_condition(phase: dict) -> dict:
    kind = _gate_kind(phase)
    if kind not in _GATE_CONDITIONS:
        raise UnroutablePhase(
            f"phase '{phase.get('id')}' uses the gate '{kind}', which the runner cannot check; use one of {sorted(_GATE_CONDITIONS)}"
        )
    return _GATE_CONDITIONS[kind]


def _refuse_repeats(refs: list[str]) -> None:
    # A run holds each loop once, so a second use would route from the first one's edges.
    repeated = sorted({ref for ref in refs if refs.count(ref) > 1})
    if repeated:
        raise UnroutablePhase(f"a loop can appear in only one phase; repeated: {', '.join(repeated)}")
