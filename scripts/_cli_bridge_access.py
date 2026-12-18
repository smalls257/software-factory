"""Who may reach the host Claude bridge, and where it may run (F-10).

The bridge executes the CLI on the operator's host with permissions bypassed, so every gate here fails
closed: no token configured means no access, not the old published default (Silent Fallback).
"""
from __future__ import annotations

import os
from pathlib import Path

try:
    from scripts._claude_bridge_mcp import REPO_ROOT
except ImportError:
    from _claude_bridge_mcp import REPO_ROOT  # type: ignore[no-redef]

PUBLISHED_DEFAULT_TOKEN = "local-dev-bridge"
STUDIO_ORIGINS = ("http://localhost:3000", "http://127.0.0.1:3000")


def configured_token() -> str:
    """The per-install token, or empty when none (or the retired published default) is set."""
    token = (os.environ.get("HOST_CLI_BRIDGE_TOKEN") or "").strip()
    return "" if token == PUBLISHED_DEFAULT_TOKEN else token


def token_problem() -> str | None:
    if configured_token():
        return None
    return ("HOST_CLI_BRIDGE_TOKEN is unset or is the retired published default; "
            "run `factory init` to generate a per-install token")


def origin_allowed(origin: str | None) -> bool:
    """Browsers always send Origin; the orchestrator and worker send none, so absence is not a browser."""
    if origin is None:
        return True
    configured = os.environ.get("HOST_CLI_BRIDGE_ALLOWED_ORIGINS")
    allowed = [o.strip() for o in configured.split(",") if o.strip()] if configured else list(STUDIO_ORIGINS)
    return origin in allowed


def cwd_allowed(path: str) -> bool:
    resolved = Path(path).resolve()
    return any(resolved.is_relative_to(root) for root in _allowed_roots())


def _allowed_roots() -> list[Path]:
    configured = os.environ.get("HOST_CLI_BRIDGE_ALLOWED_ROOTS")
    raw = [p for p in configured.split(os.pathsep) if p] if configured else [str(REPO_ROOT), str(Path.home() / ".software-factory")]
    return [Path(p).resolve() for p in raw]
