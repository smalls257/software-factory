"""Runtime configuration helpers — reads env vars at call time so tests can override."""

from __future__ import annotations

import os


def context_service_url() -> str:
    return os.environ.get("FACTORY_CONTEXT_SERVICE_URL", "http://localhost:8090")
