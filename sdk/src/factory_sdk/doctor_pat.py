"""factory doctor, personal-access-token mode: ask GitHub whether the token works.

Violation prevented: Paper Tiger. Doctor used to pass any non-empty GITHUB_TOKEN, so a developer
with a revoked token or a token without the `workflow` scope got a green doctor and a failed run.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import httpx

from factory_sdk.doctor import ProbeResult, ProbeStatus, probe_github_token

_REQUIRED_CLASSIC_SCOPES = ("repo", "workflow")
_FINE_GRAINED_PERMISSIONS = (
    "Contents: read and write, Pull requests: read and write, Issues: read and write, "
    "Workflows: read and write, Metadata: read"
)
_APP_SETTINGS = ("GITHUB_APP_ID", "GITHUB_APP_INSTALLATION_ID", "GITHUB_APP_PRIVATE_KEY", "GITHUB_APP_PRIVATE_KEY_PATH")


@dataclass(frozen=True)
class TokenIdentity:
    """What GitHub said about a token. `scopes` is None for tokens that have none to read."""

    status: int | None
    login: str
    scopes: str | None
    error: str


def github_auth_mode(env: Mapping[str, str]) -> str:
    """"pat" or "app", by the same rule the factory itself uses to choose an identity."""
    mode = env.get("GITHUB_AUTH_MODE", "auto").strip().lower() or "auto"
    if mode in ("pat", "app"):
        return mode
    has_app = any(env.get(k, "").strip() for k in _APP_SETTINGS)
    has_token = bool(env.get("GITHUB_TOKEN", "").strip())
    return "pat" if has_token and not has_app else "app"


def fetch_token_identity_http(token: str) -> TokenIdentity:
    try:
        resp = httpx.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=5.0,
        )
    except httpx.HTTPError as exc:
        return TokenIdentity(status=None, login="", scopes=None, error=str(exc) or type(exc).__name__)
    login = resp.json().get("login", "") if resp.is_success else ""
    return TokenIdentity(resp.status_code, login, resp.headers.get("X-OAuth-Scopes"), "")


def probe_github_pat(
    env: Mapping[str, str],
    fetch_identity: Callable[[str], TokenIdentity] | None = None,
) -> ProbeResult:
    present = probe_github_token(env)
    if present.status is not ProbeStatus.PASS:
        return present
    identity = (fetch_identity or fetch_token_identity_http)(env["GITHUB_TOKEN"].strip())
    if identity.status != 200:
        return _rejected(identity)
    if identity.scopes is None:
        return _fine_grained(identity)
    return _classic(identity)


def probe_token_if_set(
    env: Mapping[str, str],
    fetch_identity: Callable[[str], TokenIdentity] | None = None,
) -> ProbeResult | None:
    """A FAIL when a configured token is dead, whatever the mode; None when it is unset or works.

    Mode is not a safe gate: the orchestrator's mode can be switched over its API while .env still
    says "app", and the dead token then reaches the worker with doctor green.
    """
    token = env.get("GITHUB_TOKEN", "").strip()
    if not token:
        return None
    identity = (fetch_identity or fetch_token_identity_http)(token)
    return None if identity.status == 200 else _rejected(identity)


def _rejected(identity: TokenIdentity) -> ProbeResult:
    if identity.status is None:
        return _fail(f"could not reach api.github.com: {identity.error}", "check your network, then run `factory doctor` again")
    return _fail(
        f"GitHub rejected GITHUB_TOKEN (GET /user returned {identity.status})",
        "the token is expired or revoked, or was copied wrong: create a new one at "
        "https://github.com/settings/tokens and set GITHUB_TOKEN in .env",
    )


def _classic(identity: TokenIdentity) -> ProbeResult:
    granted = {scope.strip() for scope in identity.scopes.split(",")}
    missing = [scope for scope in _REQUIRED_CLASSIC_SCOPES if scope not in granted]
    if missing:
        return _fail(
            f"token for {identity.login} is missing scopes: {', '.join(missing)}",
            f"edit the token at https://github.com/settings/tokens and tick: {', '.join(missing)} "
            "(`repo` to push and open pull requests, `workflow` to add workflow files)",
        )
    return ProbeResult("GITHUB_TOKEN", ProbeStatus.PASS, f"personal access token for {identity.login} (scopes: {identity.scopes})", "")


def _fine_grained(identity: TokenIdentity) -> ProbeResult:
    detail = (
        f"fine-grained token for {identity.login}; GitHub does not show its permissions, so confirm it has "
        f"{_FINE_GRAINED_PERMISSIONS}, on every repository the factory works in"
    )
    return ProbeResult("GITHUB_TOKEN", ProbeStatus.PASS, detail, "")


def _fail(detail: str, remediation: str) -> ProbeResult:
    return ProbeResult("GITHUB_TOKEN", ProbeStatus.FAIL, detail, remediation)
