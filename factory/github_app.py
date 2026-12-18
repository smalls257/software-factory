"""GitHub authentication from the worker's own environment: User PAT or App installation tokens.

Supports named identities ("primary", "reviewer") and three auth modes matching
C# GitHubAppTokenProvider (`GITHUB_AUTH_MODE` = "auto" | "pat" | "app"):
  - Direct PAT mode (`GITHUB_AUTH_MODE=pat`, or `auto` when App credentials are unset):
    returns `GITHUB_TOKEN` or `GH_TOKEN`.
  - Direct GitHub App mode (`{prefix}_ID`, `{prefix}_INSTALLATION_ID`, `{prefix}_PRIVATE_KEY*`):
    mints a short-lived RS256 installation access token, optionally narrowed per run.

The orchestrator never hands a token to the worker: custody of GitHub credentials stays on the host
that uses them, so the control plane holds names only.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass

import httpx
import jwt  # PyJWT

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _AppIdentity:
    prefix: str
    bot_name: str


_IDENTITIES: dict[str, _AppIdentity] = {
    "primary": _AppIdentity(prefix="GITHUB_APP", bot_name="software-factory-agents[bot]"),
    "reviewer": _AppIdentity(prefix="REVIEWER_GITHUB_APP", bot_name="software-factory-reviewer[bot]"),
}
_PLACEHOLDERS = frozenset({"", "0", "none", "set-me", "placeholder", "changeme", "your-token", "your_token", "your-app-id", "your_app_id"})


def _resolve_prefix(identity: str) -> str:
    identity_config = _IDENTITIES.get(identity)
    if identity_config is None:
        raise RuntimeError(f"Unknown GitHub App identity: '{identity}'")
    return identity_config.prefix


def _is_configured(val: str | None) -> bool:
    cleaned = (val or "").strip()
    return bool(cleaned) and cleaned.lower() not in _PLACEHOLDERS and not (cleaned.startswith("<") and cleaned.endswith(">"))


def _pat_from_env() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN"):
        val = os.environ.get(key, "").strip()
        if _is_configured(val):
            return val
    return None


def _has_app_credentials(prefix: str) -> bool:
    has_key = _is_configured(os.environ.get(f"{prefix}_PRIVATE_KEY")) or _is_configured(
        os.environ.get(f"{prefix}_PRIVATE_KEY_PATH")
    )
    return (
        _is_configured(os.environ.get(f"{prefix}_ID"))
        and _is_configured(os.environ.get(f"{prefix}_INSTALLATION_ID"))
        and has_key
    )


def active_auth_mode() -> str:
    """"pat" or "app": which kind of GitHub identity this worker acts as, from its own env."""
    return "pat" if _env_selects_pat(_resolve_prefix("primary")) else "app"


def _env_selects_pat(prefix: str) -> bool:
    mode = (os.environ.get("GITHUB_AUTH_MODE") or "auto").strip().lower()
    return mode == "pat" or (mode == "auto" and not _has_app_credentials(prefix) and _pat_from_env() is not None)


def _load_private_key(prefix: str) -> str:
    raw = os.environ.get(f"{prefix}_PRIVATE_KEY", "")
    if raw:
        return raw
    path = os.environ.get(f"{prefix}_PRIVATE_KEY_PATH", "")
    if path:
        with open(os.path.expanduser(path)) as fh:
            return fh.read()
    raise RuntimeError(
        f"No GitHub App private key found for prefix '{prefix}'. "
        f"Set {prefix}_PRIVATE_KEY or {prefix}_PRIVATE_KEY_PATH."
    )


def _require_env(prefix: str, suffix: str) -> str:
    var_name = f"{prefix}_{suffix}"
    value = os.environ.get(var_name, "")
    if not _is_configured(value):
        raise RuntimeError(f"GitHub App identity not configured: {var_name} not set")
    return value


def _mint_app_token(
    prefix: str, repositories: list[str] | None = None, permissions: dict[str, str] | None = None,
) -> str:
    app_id = _require_env(prefix, "ID")
    installation_id = _require_env(prefix, "INSTALLATION_ID")
    private_key = _load_private_key(prefix)
    now = int(time.time())
    app_jwt = jwt.encode({"iat": now - 60, "exp": now + 540, "iss": app_id}, private_key, algorithm="RS256")
    response = httpx.post(
        f"https://api.github.com/app/installations/{installation_id}/access_tokens",
        headers={"Authorization": f"Bearer {app_jwt}", "Accept": "application/vnd.github+json"},
        **_narrowing(repositories, permissions),
    )
    response.raise_for_status()
    return response.json()["token"]


def _narrowing(repositories: list[str] | None, permissions: dict[str, str] | None) -> dict:
    body = {k: v for k, v in (("repositories", repositories), ("permissions", permissions)) if v}
    return {"json": body} if body else {}


def get_installation_token(
    identity: str = "primary",
    repositories: list[str] | None = None,
    permissions: dict[str, str] | None = None,
) -> str:
    """Return a GitHub token from this worker's env: its PAT, or a freshly minted App token.

    `repositories`/`permissions` narrow an App token only; a PAT's scope is fixed at creation."""
    prefix = _resolve_prefix(identity)
    if _env_selects_pat(prefix):
        return _require_pat()
    return _mint_app_token(prefix, repositories, permissions)


def configured_identities() -> list[str]:
    """Identities this worker can act as. PAT mode has one identity, shared by every role."""
    ready = [name for name, ident in _IDENTITIES.items() if _has_app_credentials(ident.prefix)]
    if "primary" not in ready and _pat_from_env() is not None:
        ready.insert(0, "primary")
    return ready


def has_codespaces_token() -> bool:
    return _is_configured(os.environ.get("GH_TOKEN"))


def warn_if_classic_pat() -> None:
    """A classic `ghp_` PAT reaches every repo its owner can, so a leaked sandbox token is far worse."""
    if (pat := _pat_from_env()) and pat.startswith("ghp_"):
        logger.warning(
            "GitHub PAT is a classic token (ghp_...): replace it with a fine-grained PAT limited to the "
            "repositories the factory works on, or switch the worker to a GitHub App"
        )


def _require_pat() -> str:
    if pat := _pat_from_env():
        return pat
    raise RuntimeError("GitHub PAT mode selected, but neither GITHUB_TOKEN nor GH_TOKEN is configured")


def get_bot_name(identity: str = "primary") -> str:
    """Return the [bot] display name for the given identity."""
    identity_config = _IDENTITIES.get(identity)
    if identity_config is None:
        raise RuntimeError(f"Unknown GitHub App identity: '{identity}'")
    return identity_config.bot_name
