"""Engine failure classification (D10): which failures are worth another attempt.

Buffer: a pure function over the text an engine left behind, so retry policy is tested
from recorded samples with no process, network or clock.
"""

from __future__ import annotations

import re

from factory.engines.types import EngineName, FailureKind

# A bad model name, credential or request cannot change between attempts, so retrying only
# burns the backoff budget and tells the reader to look at the network. The CLI engine's
# `unrecognized_model` tag is deliberately absent: it prints on stderr for every request to a
# model outside its built-in list, including runs that work, so it says nothing about failure.
_PERMANENT_PATTERN = re.compile(
    r"unknown model|model not found|model_not_found|no such model"
    r"|selected model|auth_error|authentication|unauthorized|invalid api key|permission denied"
    r"|jinja exception|chat template|invalid_request|invalid configuration|bad request"
    r"|\b(?:400|401|403|404|422)\b",
)
# A server that is down, busy or slow can answer the same request later.
_TRANSIENT_PATTERN = re.compile(
    r"connection refused|econnrefused|connection error|connection reset|econnreset"
    r"|unreachable|timed? ?out|rate[ _]limit|too many requests|overloaded|temporarily"
    r"|name resolution|enotfound|\b(?:429|5\d\d)\b",
)


def classify_failure(engine: EngineName, status: str, provider_errors: list[str], stderr: str) -> FailureKind:
    """PERMANENT only when the engine's own words say a retry cannot help."""
    # The model answered on every turn of a run that ran out of time or turns, so nothing about the
    # server is broken; the CLI's own diagnostics on such a run's stderr are not evidence of a fault.
    if status in ("timeout", "max_turns"):
        return FailureKind.TRANSIENT
    evidence = " ".join([*provider_errors, stderr or ""]).lower()
    if _PERMANENT_PATTERN.search(evidence):
        return FailureKind.PERMANENT
    # No recognizable signal: keep today's behavior (retry within budget) rather than
    # declaring an error final on a guess. Both engines share the vocabulary because the
    # servers behind them do; `engine` stays in the signature so an adapter can diverge.
    return FailureKind.TRANSIENT
