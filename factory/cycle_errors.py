"""Cycle failure types that carry no infrastructure imports.

Violation prevented: Infected Core. The secret resolvers raise this, and the composition core reaches them
transitively; defining it beside the provider-binding HTTP client would drag that client into the core.
"""
from __future__ import annotations


class NonRetryableCycleError(RuntimeError):
    """Deterministic setup/config failure that must fail the cycle immediately."""
