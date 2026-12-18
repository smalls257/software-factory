"""The worker's secret store port.

Violation prevented: Infected Core. Resolution and pre-flight depend on this Protocol, so a secret
manager is a new class, not a rewrite. Implementations (file, directory, env) belong to stream B.
"""
from __future__ import annotations

from typing import Protocol

from factory.result import Result


class SecretSource(Protocol):
    def names(self) -> frozenset[str]:
        """Canonical (lowercase) names this source can satisfy. Never values."""

    def read(self, name: str) -> Result[str]:
        """The value for a canonical name, or an Err naming the secret and the source. Never log the Ok value."""

    def describe(self) -> str:
        """Where the secrets come from (e.g. 'file,env'), for logs and the readiness report."""
