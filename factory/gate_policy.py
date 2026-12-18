"""Gate-policy composition seam (round-2 finding #9, a missing_seam).

A gate node's own machinery can fail to produce a verdict — invalid model
output after retries, a crashed analyzer, an unreachable approval channel.
The verdict it CANNOT compute must not be faked. This module lets a node
declare, in graph metadata, what the runner should do in that case:
fail_open, fail_closed, or route_to_human. Nodes declared as safety gates
(NodeDef.type == "gate") default to fail_closed — a gate that cannot judge
must not report a pass. That default is the anti-Silent-Fallback / Sensor
rule made structural.

The RUNNER — not the node — selects the outcome from the declared policy, so
an operator adds a new gate node and picks its posture in metadata without
touching runner code.
"""

from __future__ import annotations

import logging
from enum import Enum

from factory.failure_category import INFRA

logger = logging.getLogger(__name__)


class GatePolicy(str, Enum):
    FAIL_OPEN = "fail_open"
    FAIL_CLOSED = "fail_closed"
    ROUTE_TO_HUMAN = "route_to_human"


class GateMachineryError(Exception):
    """Raised by a gate node when its own machinery cannot produce a verdict.

    Distinct from an adverse verdict (review "changes requested", tests failed,
    human rejected): those ARE verdicts and route normally. This is raised only
    when the gate could not judge at all. The node hands the runner both the
    pass outcome and the fail outcome for its own verdict fields; the declared
    policy — not the node — decides which the runner applies.
    """

    def __init__(
        self,
        reason: str,
        *,
        pass_patch: dict,
        fail_patch: dict,
        human_patch: dict | None = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.pass_patch = pass_patch
        self.fail_patch = fail_patch
        self.human_patch = human_patch if human_patch is not None else fail_patch


class GateInfraUnavailable(GateMachineryError):
    """The gate's own tooling (an interpreter, analyser or command) is missing
    or broken, so no verdict exists and no agent action can produce one.

    Under fail_closed the plain fail patch is the wrong outcome for this case:
    a gate's fail patch is shaped for an adverse VERDICT, so its feedback
    edges hand the coder a cause ("lizard not installed") it cannot act on and
    burn its retries. The runner stamps the cause instead (see
    infra_failure_patch) and the graph escalates to a human.
    """


def resolve_gate_policy(node_def) -> GatePolicy:
    """Resolve the effective policy for a node.

    Explicit declaration wins. Absent that, a safety gate (type == "gate")
    defaults to fail_closed; any other node defaults to fail_open.

    getattr-based reading is deliberate — it accepts NodeDef and any
    duck-typed stand-in without an import. But that same leniency means a
    plain dict (or any object with neither attribute) reads as "no policy,
    not a gate" and silently resolves FAIL_OPEN — turning a broken gate into
    a passed run instead of a blocked one. Reject the shape instead of
    guessing a posture for it.
    """
    if not hasattr(node_def, "gate_policy") and not hasattr(node_def, "type"):
        raise TypeError(
            f"resolve_gate_policy: {type(node_def).__name__!r} exposes neither "
            "'gate_policy' nor 'type' — a NodeDef-like object is required, "
            "not a raw dict or catalog config."
        )
    declared = getattr(node_def, "gate_policy", None)
    if declared is not None:
        return declared if isinstance(declared, GatePolicy) else GatePolicy(declared)
    if getattr(node_def, "type", None) == "gate":
        return GatePolicy.FAIL_CLOSED
    return GatePolicy.FAIL_OPEN


def select_gate_outcome(policy: GatePolicy, error: GateMachineryError) -> dict:
    """Pick the node-supplied outcome patch dictated by the declared policy."""
    if policy is GatePolicy.FAIL_OPEN:
        return error.pass_patch
    if policy is GatePolicy.ROUTE_TO_HUMAN:
        # An operator who declared route_to_human but whose gate supplied no
        # distinct human_patch silently gets the fail patch (the __init__
        # default). That is the very Silent Fallback this primitive exists to
        # prevent — surface the degradation so the block is not invisible.
        if error.human_patch is error.fail_patch:
            logger.warning(
                "route_to_human resolving to the fail patch for '%s': the gate "
                "supplied no distinct human_patch, so routing degrades to "
                "fail_closed. Provide human_patch to route to a human.",
                error.reason,
            )
        return error.human_patch
    return error.fail_patch  # FAIL_CLOSED


def apply_gate_policy_on_failure(node_fn, node_def, state) -> dict:
    """Single enforcement point: run a node; if its gate machinery could not
    judge, apply the node's declared policy instead of a hardcoded default.

    Non-gate nodes never raise GateMachineryError, so this is transparent to
    them and to healthy gates. Genuine bugs (any other exception) propagate.
    """
    try:
        return node_fn(state)
    except GateMachineryError as exc:
        policy = resolve_gate_policy(node_def)
        logger.warning(
            "gate '%s' machinery failure: %s — applying declared policy '%s'",
            getattr(node_def, "id", "?"), exc.reason, policy.value,
        )
        outcome = select_gate_outcome(policy, exc)
        if policy is GatePolicy.FAIL_CLOSED and isinstance(exc, GateInfraUnavailable):
            return {**outcome, **infra_failure_patch(getattr(node_def, "id", "?"), exc.reason)}
        return outcome


def infra_failure_patch(gate_id: str, cause: str) -> dict:
    """State that makes PipelineGraph.resolve_next escalate, naming the cause.

    `gate_infra_failure` is the routing signal; `error` carries the same cause
    into the escalation report and the run's failure record.
    """
    infra_cause = f"gate '{gate_id}' could not judge: {cause}"
    return {
        "gate_infra_failure": infra_cause,
        "error": f"INFRA: {infra_cause}",
        "error_category": INFRA,
    }
