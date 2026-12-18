"""Last line of defense: no process is started with a `secret://` ref still in its env.

Violation prevented: Silent Fallback. An unresolved ref sent as an API key fails as a baffling 401
inside the sandbox; refusing here names the env key at the seam every backend shares.
"""
from __future__ import annotations

from collections.abc import Mapping

from factory.secrets.reference import SECRET_REF_PREFIX


class UnresolvedSecretError(RuntimeError):
    """An env bound for a sandbox still carries a secret:// reference."""


def refuse_unresolved(env: Mapping[str, object]) -> None:
    unresolved = sorted(k for k, v in env.items() if isinstance(v, str) and v.startswith(SECRET_REF_PREFIX))
    if unresolved:
        raise UnresolvedSecretError(f"env still holds unresolved secret references for: {', '.join(unresolved)}")
