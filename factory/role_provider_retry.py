"""Retry policy for provider outages during a role run.

Prevents a Silent Fallback: an outage is retried with a visible, logged, bounded
backoff and ends in a raised AgentExecutionError, never in a fake empty report.
"""

from __future__ import annotations

import logging
import os
import time

from factory.engines.failure import classify_failure
from factory.engines.types import FailureKind
from factory.role_failures import AgentExecutionError, _transient_reason

_logger = logging.getLogger(__name__)


_PROVIDER_RETRY_ATTEMPTS = int(os.getenv("FACTORY_PROVIDER_RETRY_ATTEMPTS", "5"))
_PROVIDER_RETRY_BASE_SECONDS = float(os.getenv("FACTORY_PROVIDER_RETRY_BASE_SECONDS", "10"))
_PROVIDER_RETRY_MAX_SECONDS = float(os.getenv("FACTORY_PROVIDER_RETRY_MAX_SECONDS", "120"))


def _classify_attempt(parsed, result) -> str:
    """Classify attempt as accept / provider_retry / content_retry (output-first)."""
    if parsed is not None:
        return "accept"
    if not result.succeeded:
        return "provider_retry"
    return "content_retry"


def _provider_failure_error(role_name: str, failures: int, result) -> AgentExecutionError | None:
    """The error to raise now, or None while another attempt can still help."""
    kind = classify_failure(getattr(result, "engine", "pi"), result.status, result.provider_errors, result.raw_stderr)
    if kind is FailureKind.TRANSIENT and failures < _PROVIDER_RETRY_ATTEMPTS:
        return None
    return AgentExecutionError(role_name, failures, result.status, result.raw_stderr or "", kind, result.provider_errors)


def _provider_backoff_delay(failure_number: int) -> float:
    return min(_PROVIDER_RETRY_BASE_SECONDS * (2 ** (failure_number - 1)), _PROVIDER_RETRY_MAX_SECONDS)


def _wait_out_provider(failure_number: int, role_name: str, result) -> None:
    delay = _provider_backoff_delay(failure_number)
    _logger.warning(
        "%s agent process did not complete (status=%s rc=%s) — %s; retry %d/%d after %.0fs. stderr tail: %s",
        role_name, result.status, result.returncode, _transient_reason(result.status),
        failure_number, _PROVIDER_RETRY_ATTEMPTS, delay,
        (result.raw_stderr or "")[-300:],
    )
    time.sleep(delay)
