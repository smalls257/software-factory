"""Shared X-Api-Key header injector for every Python -> orchestrator HTTP call.

The orchestrator's default authorization policy is RequireAuthenticatedUser;
without this header every request 401s. Centralizing the header here means a
future per-user rotation only touches one file.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

_WARNED_ONCE = False


def auth_headers() -> dict[str, str]:
    """Return {"X-Api-Key": "<value>"} or {} if unset.

    Logs a warning the first time it is called with no key configured so
    operators see one loud signal instead of a 401 storm.
    """
    key = os.environ.get("ORCHESTRATOR_API_KEY", "")
    tool_token = os.environ.get("ORCHESTRATOR_TOOL_TOKEN", "")
    if not key and tool_token:
        # Helper containers get a read-only expiring token instead of the machine key.
        return {"X-Tool-Token": tool_token}
    if not key:
        _warn_once_that_no_key_is_set()
        return {}
    return {"X-Api-Key": key}


def _warn_once_that_no_key_is_set() -> None:
    global _WARNED_ONCE
    if not _WARNED_ONCE:
        logger.warning("ORCHESTRATOR_API_KEY is not set; orchestrator HTTP calls will 401.")
        _WARNED_ONCE = True
