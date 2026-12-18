"""Phase, gate, convergence and slot builders used by `loop.phases(...)`.

Slots declare a Loop's parameters; phases, gates and convergence describe how
a phased/repeating Loop advances. Kept in its own leaf module so `loop.py`
stays the single authoring entry point without owning the builder details.
"""

from __future__ import annotations

from typing import Any, Literal


class _GateNamespace:
    @staticmethod
    def always_done() -> dict[str, Any]:
        return {"type": "always_done", "params": {}}

    @staticmethod
    def all_tasks_completed() -> dict[str, Any]:
        return {"type": "all_tasks_completed", "params": {}}

    @staticmethod
    def agent_signals_done(*, signal: str) -> dict[str, Any]:
        """Gate that completes when the agent has emitted ``signal`` for this phase.

        The walker's AgentSignalsDoneGate matches by signal name AND phase name; a
        stale signal from a previous phase will not satisfy a later phase's gate.
        """
        return {"type": "agent_signals_done", "params": {"signal": signal}}

    @staticmethod
    def no_critical_issues() -> dict[str, Any]:
        return {"type": "no_critical_issues", "params": {}}

    @staticmethod
    def deploy_healthy() -> dict[str, Any]:
        return {"type": "deploy_healthy", "params": {}}

    @staticmethod
    def pull_request_merged() -> dict[str, Any]:
        """Advance only once the pull request is merged. A pull request left open for a person ends the run."""
        return {"type": "pull_request_merged", "params": {}}

    @staticmethod
    def reports_collected(*, min: int = 1) -> dict[str, Any]:
        if min < 1:
            raise ValueError(f"reports_collected requires min >= 1; got {min}")
        return {"type": "reports_collected", "params": {"min": min}}

    @staticmethod
    def scripted(expr: dict[str, Any]) -> dict[str, Any]:
        """Compose new gate behaviors from existing named gates + signal_count.

        The `expr` argument is an AST built from factory_sdk.dsl.expr
        builders (all_of, any_of, gate, signal_count). The walker's
        ScriptedGate parses and evaluates the AST at gate-check time.
        """
        if not isinstance(expr, dict):
            raise TypeError(
                f"gate.scripted expects an AST dict from factory_sdk.dsl.expr; "
                f"got {type(expr).__name__}")
        return {"type": "scripted", "params": {"expr": expr}}


gate = _GateNamespace()


def convergence(
    *,
    metric: str,
    threshold: float,
    window: int = 3,
) -> dict[str, Any]:
    """Convergence config consumed by ConvergenceTerminator.

    Stops the loop early when ``metric`` stays strictly below ``threshold``
    for ``window`` consecutive cycles. Always pair with ``max_cycles`` —
    convergence is a refinement, not a replacement, for the cycle budget.
    """
    if window < 1:
        raise ValueError(f"convergence window must be >= 1; got {window}")
    if threshold <= 0:
        raise ValueError(f"convergence threshold must be > 0; got {threshold}")
    return {"metric": metric, "threshold": threshold, "window": window}


class PhaseBuilder:
    """SP1: lifecycles=[...] replaces legacy lifecycle=str + agents=list.

    pending_reason carries the SP2 debt on phases that previously declared
    agents=. None for genuinely gate-only checkpoints.
    """
    def __init__(
        self,
        id: str,
        *,
        type: str,
        name: str | None = None,
        environment: str | None = None,
        lifecycles: list[str] | None = None,
        gate: dict[str, Any] | None = None,
        on_failure: str | None = None,
        pending_reason: str | None = None,
    ) -> None:
        self.id = id
        self.type = type
        self.name = name or id
        self.environment = environment
        self.lifecycles = lifecycles or []
        self.gate = gate
        self.on_failure = on_failure
        self.pending_reason = pending_reason

    def to_payload(self, order: int) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "order": order,
            "environment": self.environment,
            "lifecycles": [{"ref": _pinned_lifecycle_ref(ref)} for ref in self.lifecycles],
            "gate_config": self.gate,
            "on_failure": self.on_failure,
            "pending_reason": self.pending_reason,
        }


def _pinned_lifecycle_ref(ref: str) -> str:
    """A `lifecycles=[...]` entry is loop-kind by construction — there is no
    other kind a phase's lifecycle can name. `phase("intake",
    lifecycles=["intake@1"])` therefore stores `"loop:intake@1"`, the same
    "kind:name@version" grammar `pin_resolver` walks everywhere else, without
    asking the author to spell the `loop:` kind prefix themselves (Filter:
    the ref-kind prefix is an implementation detail of the closure walker,
    not part of the author-facing grammar).

    `${slot}` placeholders pass through unprefixed — their value does not
    exist until cut, so there is nothing yet to pin (Fable ruling #2:
    "version selection is a human act... the system resolves refs exactly
    once, at pin-cut"). Grammar validation of the non-placeholder form (does
    it actually carry `@version`?) happens at publish, in context-service —
    this function only marks *which kind* the ref is, it does not validate
    it; a bare literal like `lifecycles=["intake"]` becomes `"loop:intake"`,
    which still fails publish-time grammar validation for lacking a version.
    """
    if ref.startswith("${"):
        return ref
    return f"loop:{ref}"


def phase(
    id: str,
    *,
    type: str,
    name: str | None = None,
    environment: str | None = None,
    lifecycles: list[str] | None = None,
    gate: dict[str, Any] | None = None,
    on_failure: str | None = None,
    pending_reason: str | None = None,
) -> PhaseBuilder:
    """SP1: `lifecycles=` replaces legacy `lifecycle=`/`agents=`.

    The kwargs list is the rejection mechanism — passing `agents=` or `lifecycle=`
    raises TypeError because they are not in the signature.
    """
    return PhaseBuilder(
        id, type=type, name=name, environment=environment,
        lifecycles=lifecycles, gate=gate, on_failure=on_failure,
        pending_reason=pending_reason,
    )


SlotType = Literal["string", "int", "enum", "lifecycle_ref", "env"]


class SlotBuilder:
    def __init__(
        self,
        name: str,
        *,
        type: SlotType,
        default: Any = None,
        choices: list[str] | None = None,
        description: str = "",
    ) -> None:
        self.name = name
        self.type = type
        self.default = default
        self.choices = choices
        self.description = description

    def to_payload(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "default": self.default,
            "choices": self.choices,
            "description": self.description,
        }


def slot(
    name: str,
    *,
    type: SlotType,
    default: Any = None,
    choices: list[str] | None = None,
    description: str = "",
) -> SlotBuilder:
    return SlotBuilder(
        name, type=type, default=default,
        choices=choices, description=description,
    )
