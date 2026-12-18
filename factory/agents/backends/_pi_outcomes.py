"""Result and outcome types a PI run reports, and the exceptions that carry them to the caller."""

from __future__ import annotations

from dataclasses import dataclass, field



# ── Result type ───────────────────────────────────────────────────────────────

@dataclass
class PIResult:
    text: str
    tokens: int
    status: str
    returncode: int
    raw_stderr: str
    # One per LLM completion; tokens/turn tells a repetition loop (many cheap turns) from context blowup.
    turns: int = 0
    budget_outcome: "BudgetOutcome | None" = None
    process_exit_outcome: "ProcessExitOutcome | None" = None
    # The stderr line pi printed when an extension we named with -e did not load.
    extension_failure: str | None = None
    # PI's schema layer rejects a malformed tool call before the tool runs; that differs from
    # "the tool ran and wrote nothing", so callers need the two named separately.
    tool_validation_errors: list[str] = field(default_factory=list)
    # PI narrates a failed provider call only through auto_retry_* events, then ends the turn with
    # zero tokens; without reading them an unreachable endpoint looks like a silent empty run.
    provider_errors: list[str] = field(default_factory=list)
    # A terminal agent_end with zero tokens cannot be real model work (input tokens are always billed),
    # so _execute_pi raises a named PIProducedNoTokens instead of returning an empty "success".
    zero_token_outcome: "ZeroTokenOutcome | None" = None
    # Tool calls seen AFTER the abort for the terminal submit. Nonzero means the model won the race;
    # that work is unreviewed and must not be counted as thrashing in turn-count analysis.
    post_submit_tool_calls: int = 0

    @property
    def succeeded(self) -> bool:
        # Require both a clean exit and an explicit agent_end event.
        # returncode 0 with status "unknown" means PI crashed without completing.
        return self.returncode == 0 and self.status == "completed"


@dataclass(frozen=True)
class TurnBudget:
    """Per-attempt limits enforced by the event loop, not the PI CLI.

    PI's RPC mode takes no native turn/time-limit flag (verified against
    _local_cmd/_container_cmd/_write_pi_config — nothing here writes one), so
    the budget is enforced where the turns are actually observed: the
    _pipe_stdout event loop via _turn_budget_watchdog.
    """
    max_turns: int
    wall_seconds: int


@dataclass(frozen=True)
class BudgetOutcome:
    """Which budget was exhausted, and by how much — carried onto PIResult
    so _execute_pi can raise a TurnBudgetExceeded naming the exact cause."""
    kind: str
    consumed: float
    limit: int


@dataclass(frozen=True)
class ProcessExitOutcome:
    """pi's process ended on its own — killed, crashed, missing image, bad
    config — before the event stream ever reported a terminal status. Carried
    onto PIResult so the caller reports what actually happened (task #65)
    instead of waiting out the full budget and misreporting exhaustion."""
    returncode: int
    stderr_tail: str


@dataclass(frozen=True)
class ZeroTokenOutcome:
    """A terminal agent_end reported zero tokens consumed.

    Carried onto PIResult (computed in _build_pi_result, mirroring
    BudgetOutcome / ProcessExitOutcome) so _execute_pi can raise a
    PIProducedNoTokens naming the exact turn count instead of returning a
    result that looks like an ordinary, if empty, success."""
    turns: int


class PIProcessExitedEarly(RuntimeError):
    """pi's process exited without ever emitting agent_end/error.

    A killed or crashed pi never narrates its own end, so a wait that only
    watches the event stream (task #46's _turn_budget_watchdog) sat out the
    full wall-clock budget before concluding "budget exhausted" — a false
    diagnosis for a process that never ran at all. This is raised instead,
    naming the real exit code so the operator isn't told the agent ran too
    long when it didn't run.
    """

    def __init__(self, *, log_label: str, outcome: ProcessExitOutcome) -> None:
        tail = f" — stderr: {outcome.stderr_tail}" if outcome.stderr_tail else ""
        super().__init__(
            f"pi exited with code {outcome.returncode} before completing "
            f"[{log_label}]{tail}"
        )
        self.log_label = log_label
        self.outcome = outcome


class PIExtensionNotLoaded(RuntimeError):
    """An extension the launch named with -e failed to load. pi only warns and runs on without it,
    so the agent would work with the wrong tools: unbounded bash, or no submit tool at all."""

    def __init__(self, *, log_label: str, stderr_line: str) -> None:
        super().__init__(f"pi did not load an extension it was told to [{log_label}]: {stderr_line}")
        self.log_label = log_label


class TurnBudgetExceeded(RuntimeError):
    """An agent attempt exhausted its turn or wall-clock budget.

    Raised instead of returning a truncated PIResult as success — task #46
    found a test_writer run grinding for 32 minutes with no signal; treating
    that as a quiet partial result would hide the stall behind a green run.
    Propagates as an ordinary node failure so existing retry/gate logic
    handles it — no special-casing required at call sites.
    """

    def __init__(self, *, log_label: str, outcome: BudgetOutcome) -> None:
        super().__init__(
            f"PI turn budget exceeded [{log_label}]: {outcome.kind} "
            f"consumed={outcome.consumed} limit={outcome.limit} — "
            "attempt terminated, no partial success"
        )
        self.log_label = log_label
        self.outcome = outcome


class PIProducedNoTokens(RuntimeError):
    """PI reported a terminal agent_end that consumed zero tokens.

    Real model work always consumes at least the input tokens for a
    completion — a served response can be empty TEXT, but never zero
    tokens. Tracker #77 traced this to a host that returns HTTP 200 from a
    model other than the one requested (proven: a fake model id still gets
    served, silently, by whatever model the host actually holds resident).
    PI narrates that as an ordinary agent_end because nothing in its own
    event stream is anomalous — turns=1, tokens=0, no error event. This is
    raised instead of returning that as a truncated success, giving tracker
    #68's "cause unknown" a name.
    """

    def __init__(self, *, log_label: str, outcome: ZeroTokenOutcome) -> None:
        super().__init__(
            f"PI produced zero tokens on a terminal turn [{log_label}]: "
            f"turns={outcome.turns} — model produced no tokens, likely "
            "served by a different model than requested, or the provider "
            "call never reached a model"
        )
        self.log_label = log_label
        self.outcome = outcome
