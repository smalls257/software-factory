"""Classify a CLI-engine failure message, so a retry policy can tell a fault it should not retry."""

from __future__ import annotations

_AUTH_ERROR_MARKERS = (
    "not logged in", "/login", "unauthorized", "401",
    "authentication", "invalid api key", "oauth", "expired token", "sso",
)
_RATE_LIMIT_MARKERS = (
    "rate limit", "rate_limit", "429", "too many requests", "overloaded", "529", "quota",
)
_MODEL_ERROR_MARKERS = ("unknown model", "model not found", "selected model", "jinja exception")


def classify_cli_error(message: str) -> str:
    """Classify a CLI-engine failure message into auth_error / model_error / rate_limit / provider_error."""
    lower = message.lower()
    if any(marker in lower for marker in _AUTH_ERROR_MARKERS):
        return "auth_error"
    # A model the server rejects is a configuration fault; naming it keeps the reader off the network.
    if any(marker in lower for marker in _MODEL_ERROR_MARKERS):
        return "model_error"
    if any(marker in lower for marker in _RATE_LIMIT_MARKERS):
        return "rate_limit"
    return "provider_error"
