"""factory doctor: can the configured token create the Codespaces a run may be placed in?

Violation prevented: Paper Tiger. Doctor passed a token with `repo` and `workflow`, and the
first Codespace run then failed at sandbox creation. Docker-only setups do not need the
scope, so a missing scope fails doctor only when Codespaces is the worker's default mode.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping

from factory_sdk.doctor_pat import TokenIdentity, fetch_token_identity_http
from factory_sdk.probe_result import ProbeResult, ProbeStatus

_NAME = "codespaces"
_SCOPE = "codespace"


def probe_codespaces_scope(
    env: Mapping[str, str],
    fetch_identity: Callable[[str], TokenIdentity] | None = None,
) -> ProbeResult:
    token = (env.get("GH_TOKEN") or env.get("GITHUB_TOKEN") or "").strip()
    if not token:
        return _missing_token(env)
    identity = (fetch_identity or fetch_token_identity_http)(token)
    if identity.status != 200:
        return ProbeResult(_NAME, ProbeStatus.PASS, "not checked: the GITHUB_TOKEN check above reports the token", "")
    if identity.scopes is None:
        return ProbeResult(_NAME, ProbeStatus.PASS, "fine-grained token; confirm it has Codespaces: read and write", "")
    if _SCOPE in {scope.strip() for scope in identity.scopes.split(",")}:
        return ProbeResult(_NAME, ProbeStatus.PASS, f"token for {identity.login} can create Codespaces", "")
    return _without_scope(env, identity.login)


def _codespaces_is_default(env: Mapping[str, str]) -> bool:
    return env.get("FACTORY_SANDBOX_MODE", "").strip().lower() == "codespaces"


def _missing_token(env: Mapping[str, str]) -> ProbeResult:
    if _codespaces_is_default(env):
        return ProbeResult(_NAME, ProbeStatus.FAIL, "FACTORY_SANDBOX_MODE=codespaces, but no GH_TOKEN or GITHUB_TOKEN is set",
                           "set GITHUB_TOKEN in .env to a token with the `codespace` scope")
    return ProbeResult(_NAME, ProbeStatus.PASS, "not used: no token, so runs cannot be placed in Codespaces", "")


def _without_scope(env: Mapping[str, str], login: str) -> ProbeResult:
    detail = f"token for {login} lacks the `codespace` scope, so a run placed in Codespaces is refused"
    if _codespaces_is_default(env):
        return ProbeResult(_NAME, ProbeStatus.FAIL, detail,
                           "edit the token at https://github.com/settings/tokens and tick `codespace`")
    return ProbeResult(_NAME, ProbeStatus.PASS, f"{detail}; Docker runs are unaffected", "")
