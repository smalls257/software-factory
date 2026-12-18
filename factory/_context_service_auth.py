"""Shared X-Api-Key header injector for every Python -> context-service call.

Mirror of factory/_orchestrator_auth.py. Context-service endpoints run behind a
default-deny API-key gate; without this header authenticated calls return 401.
Centralizing here means a future key rotation touches one file.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

_WARNED_ONCE = False


def context_service_auth_headers() -> dict[str, str]:
    """Return {"X-Api-Key": "<value>"} or {} if unset (warns once)."""
    key = os.environ.get("CONTEXT_SERVICE_API_KEY", "")
    if not key:
        global _WARNED_ONCE
        if not _WARNED_ONCE:
            logger.warning(
                "CONTEXT_SERVICE_API_KEY is not set; context-service calls will 401."
            )
            _WARNED_ONCE = True
        return {}
    return {"X-Api-Key": key}
