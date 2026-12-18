"""What a role run's failure looks like to its caller.

Prevents a Black Box: every way a role can end without a usable report is a named
exception carrying its category and last evidence, so callers branch on the type
instead of parsing messages.
"""

from __future__ import annotations

from factory.engines.types import FailureKind
from factory.failure_category import INFRA



class RoleOutputInvalid(Exception):
    """Raised when role output fails validation after all retries are exhausted.

    `category` mirrors whichever of the three `_missing_output_error` branches
    fired on the LAST attempt (infra / agent-capability / unknown) — or is None
    when the last attempt instead failed schema validation, a cause this class
    has no evidence to classify (tracker #76).
    """

    def __init__(
        self, role_name: str, attempts: int, last_error: str, category: str | None = None,
    ) -> None:
        super().__init__(
            f"{role_name}: invalid output after {attempts} attempt(s): {last_error}"
        )
        self.role_name = role_name
        self.attempts = attempts
        self.last_error = last_error
        self.category = category


class AgentExecutionError(Exception):
    """The agent never finished: a permanent engine error (one attempt) or an outage past the retry budget."""

    def __init__(
        self, role_name: str, attempts: int, last_status: str, last_stderr: str,
        kind: FailureKind = FailureKind.TRANSIENT, provider_errors: list[str] | None = None,
    ) -> None:
        self.role_name, self.attempts, self.kind = role_name, attempts, kind
        self.last_status, self.last_stderr, self.category = last_status, last_stderr, INFRA
        evidence = "; ".join(provider_errors or []) or (last_stderr or "").strip()
        self.last_error = _agent_failure_text(kind, attempts, last_status, evidence)
        super().__init__(f"{role_name}: {self.last_error}")


def _agent_failure_text(kind: FailureKind, attempts: int, last_status: str, evidence: str) -> str:
    # A permanent error names the engine's own words: "unreachable" would send the reader to the network.
    if kind is FailureKind.PERMANENT:
        headline = f"engine error is permanent, not retried (last status={last_status})"
    else:
        headline = f"{_transient_reason(last_status)} after {attempts} attempts (last status={last_status})"
    return f"{headline}: {evidence[-600:]}" if evidence else headline


def _transient_reason(status: str) -> str:
    # Only an errored request can point at the network; a run that hit its turn or time limit
    # reached the model on every turn, and calling it "unreachable" sends the reader the wrong way.
    return "agent provider unreachable" if status == "error" else f"agent stopped at its {status} limit"
