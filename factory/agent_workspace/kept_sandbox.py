"""The port for keeping a failed run's sandbox so a person can take it over.

Only the Codespaces backend defines the `keep_sandbox` hook: Local and Docker sandboxes live on the
worker host, so there is nothing a developer could connect to. Lives outside dispatcher.py, which is
at its size limit, and follows the same optional-hook pattern as `dispatcher.resolve_toolchains`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from factory.agent_workspace import dispatcher
from factory.result import Err, Result

KEEP_PARAM = "keep_sandbox_on_failure"


@dataclass(frozen=True)
class KeptSandbox:
    name: str
    expires_at: datetime  # timezone-aware UTC, whole seconds


def can_keep_sandbox() -> bool:
    """True when the active sandbox backend can hand a sandbox over instead of deleting it."""
    return hasattr(dispatcher._backend(), "keep_sandbox")


def cannot_keep_reason() -> str:
    """Why the active backend cannot keep a sandbox; callers surface it in the run error."""
    return f"sandbox mode {dispatcher._sandbox_mode()!r} cannot keep a sandbox"


def keep_sandbox(sandbox_id: str, run_id: str) -> Result[KeptSandbox]:
    """Mark the sandbox kept; Err names why it could not be (never a silent delete or keep)."""
    keep = getattr(dispatcher._backend(), "keep_sandbox", None)
    if keep is None:
        return Err(cannot_keep_reason())
    return keep(sandbox_id, run_id)
