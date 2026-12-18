"""Shared X-Api-Key header injector for every Python -> orchestrator HTTP call.

The orchestrator's default authorization policy is RequireAuthenticatedUser;
without this header every request 401s. Centralizing the header here means a
future per-user rotation only touches one file.

This is a loader-half module (imports os/logging only) — deliberately NOT a
copy shared with `factory._orchestrator_auth` via a runtime import, because
`factory_sdk` is a pip-installable package (`pyproject.toml`) that cannot
depend on the `factory` package. The two are kept in lockstep by hand; both
implement the same one-function contract.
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
    if not key:
        global _WARNED_ONCE
        if not _WARNED_ONCE:
            logger.warning(
                "ORCHESTRATOR_API_KEY is not set; orchestrator HTTP calls will 401."
            )
            _WARNED_ONCE = True
        return {}
    return {"X-Api-Key": key}
