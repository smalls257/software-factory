"""Where a run stopped when a step inside a nested loop asked a person to decide.

Violation prevented: Silent Fallback. Without this record a paused inner loop could only
fail, or start over and repeat work (and side effects) the run had already finished.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from factory.pipeline.step_policy import _apply_patch
from factory.state import FactoryState

if TYPE_CHECKING:
    from factory.cycle_checkpoint import CycleSession

# A resumed run gets a new sandbox and new credentials, so the paused ones must never be restored.
_RENEWED_FIELDS = ("workspace", "container_id", "provider_env", "nested_pause")


@dataclass(frozen=True)
class PauseAnswer:
    """The saved pause and the person's decision; `decision` is None until somebody answers."""
    pause: dict
    decision: dict | None

    def for_inner_loop(self) -> "PauseAnswer | None":
        inner = self.pause.get("inner")
        return PauseAnswer(inner, self.decision) if inner else None


def record_pause(
    state: FactoryState, *, at: str, cycle: int = 0, history: list[float] | None = None, inner: dict | None = None,
) -> dict:
    saved = state.model_dump(mode="json", exclude=set(_RENEWED_FIELDS))
    return {"at": at, "state": saved, "cycle": cycle, "history": list(history or []), "inner": inner}


def take_pause_answer(session: CycleSession) -> PauseAnswer | None:
    """The saved pause with its decision, taken once so a later loop in the run starts from its beginning."""
    pause, decision = session.state.nested_pause, session.gate_decision
    if pause is None:
        return None
    session.gate_decision = None
    session.state = _apply_patch(session.state, {"nested_pause": None})
    return PauseAnswer(pause, decision)


def restore_state(fresh: FactoryState, pause: dict) -> FactoryState:
    """The paused loop's own state on top of the resumed run's new sandbox."""
    renewed = {name: getattr(fresh, name) for name in _RENEWED_FIELDS}
    return FactoryState.model_validate({**pause["state"], **renewed})


def innermost(pause: dict) -> dict:
    while pause.get("inner"):
        pause = pause["inner"]
    return pause


def pause_path(node_id: str, pause: dict) -> str:
    """'deliver / build_feature / wait_for_approval', so a person can tell which approval this is."""
    steps = [node_id, pause["at"]]
    while pause.get("inner"):
        pause = pause["inner"]
        steps.append(pause["at"])
    return " / ".join(steps)


def published_commit(state_json: dict | None) -> str | None:
    """The last commit this run pushed, so a resumed run continues from it and not from main."""
    saved = state_json or {}
    commit, pause = saved.get("last_commit_sha"), saved.get("nested_pause")
    while pause:
        # An inner loop that pushed nothing still works on top of what the loops around it pushed.
        commit, pause = pause["state"].get("last_commit_sha") or commit, pause.get("inner")
    return commit
