"""Built-in edge condition resolvers for standard pipeline patterns.

Each resolver is a pure function: dict -> bool. Resolvers that need
configuration (e.g. max_attempts) expose a factory via __wrapped__.
"""

from __future__ import annotations

from typing import Final

MAX_ATTEMPTS: Final[int] = 3
MAX_FEEDBACK_ITERATIONS: Final[int] = 5
MAX_QUALITY_RETRIES: Final[int] = 2


def no_error(state: dict) -> bool:
    return not state.get("error")


def has_error(state: dict) -> bool:
    return bool(state.get("error"))


def _retry_available(state: dict, *, max_attempts: int = MAX_ATTEMPTS) -> bool:
    return state.get("attempt", 1) <= max_attempts


def _retry_exhausted(state: dict, *, max_attempts: int = MAX_ATTEMPTS) -> bool:
    return state.get("attempt", 1) > max_attempts


# Default-config versions used directly as edge resolvers
def retry_available(state: dict) -> bool:
    return _retry_available(state)

retry_available.__wrapped__ = lambda max_attempts: (
    lambda state: _retry_available(state, max_attempts=max_attempts)
)


def retry_exhausted(state: dict) -> bool:
    return _retry_exhausted(state)

retry_exhausted.__wrapped__ = lambda max_attempts: (
    lambda state: _retry_exhausted(state, max_attempts=max_attempts)
)


def gate_passed(state: dict) -> bool:
    return bool(state.get("gate_passed"))


def gate_failed(state: dict) -> bool:
    return not state.get("gate_passed")


def pr_created(state: dict) -> bool:
    return bool(state.get("pr_url") and state.get("pr_number"))


def pr_failed(state: dict) -> bool:
    return not (state.get("pr_url") and state.get("pr_number"))


def pr_merged(state: dict) -> bool:
    return bool(state.get("pr_merged"))


def classification_is(value: str):
    """Factory: returns a resolver that checks pr_classification."""
    default = "needs_human_review"

    def _resolve(state: dict) -> bool:
        # Using 'or' treats both missing key AND None value as the default.
        # state.get(key, default) only uses default when key is absent.
        actual = state.get("pr_classification") or default
        return actual == value

    return _resolve


def feedback_available(state: dict) -> bool:
    max_iter = state.get("max_feedback_iterations", MAX_FEEDBACK_ITERATIONS)
    return state.get("feedback_iteration", 0) <= max_iter


def feedback_exhausted(state: dict) -> bool:
    max_iter = state.get("max_feedback_iterations", MAX_FEEDBACK_ITERATIONS)
    return state.get("feedback_iteration", 0) > max_iter


def quality_passed(state: dict) -> bool:
    return bool(state.get("quality_passed"))


def quality_failed(state: dict) -> bool:
    return not state.get("quality_passed")


def _quality_retry_available(state: dict, *, max_retries: int = MAX_QUALITY_RETRIES) -> bool:
    return state.get("quality_attempt", 0) <= max_retries


def _quality_retry_exhausted(state: dict, *, max_retries: int = MAX_QUALITY_RETRIES) -> bool:
    return state.get("quality_attempt", 0) > max_retries


# Default-config versions used directly as edge resolvers
def quality_retry_available(state: dict) -> bool:
    return _quality_retry_available(state)

quality_retry_available.__wrapped__ = lambda max_retries: (
    lambda state: _quality_retry_available(state, max_retries=max_retries)
)


def quality_retry_exhausted(state: dict) -> bool:
    return _quality_retry_exhausted(state)

quality_retry_exhausted.__wrapped__ = lambda max_retries: (
    lambda state: _quality_retry_exhausted(state, max_retries=max_retries)
)


# ── Composed resolvers (named replacements for inline lambdas) ───────────────

def error_with_retries_left(state: dict) -> bool:
    return has_error(state) and retry_available(state)


def error_retries_exhausted(state: dict) -> bool:
    return has_error(state) and retry_exhausted(state)


def quality_failed_retries_left(state: dict) -> bool:
    return quality_failed(state) and quality_retry_available(state)


def quality_failed_retries_exhausted(state: dict) -> bool:
    return quality_failed(state) and quality_retry_exhausted(state)


def gate_failed_retries_left(state: dict) -> bool:
    return gate_failed(state) and retry_available(state)


def gate_failed_retries_exhausted(state: dict) -> bool:
    return gate_failed(state) and retry_exhausted(state)


def merge_failed(state: dict) -> bool:
    return not pr_merged(state)


def gate_passed_and_merged(state: dict) -> bool:
    return gate_passed(state) and pr_merged(state)


def gate_passed_not_merged(state: dict) -> bool:
    return gate_passed(state) and not pr_merged(state)


def gate_rejected_feedback_left(state: dict) -> bool:
    return not gate_passed(state) and feedback_available(state)


def gate_rejected_feedback_exhausted(state: dict) -> bool:
    return not gate_passed(state) and feedback_exhausted(state)
