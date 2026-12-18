"""Doctor probe for the default LLM provider in the context-service registry.

Prevents a Silent Fallback: an unreachable registry is DEFER (unchecked), never a bare
PASS, and no vendor is named, so the registry row stays the only source of truth.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from factory_sdk.probe_result import ProbeResult, ProbeStatus
from factory_sdk.registry import Fetch, keyed_fetch



_DEFAULT_REGISTRY_URL = "http://localhost:8090"


def _fetch_providers_http(registry_url: str, api_key: str = "") -> list[dict[str, Any]] | None:
    """Return provider registry rows, or None when the registry is unreachable.

    Every context-service route requires X-Api-Key, so the key travels with the
    probe; without it a healthy registry would read as unreachable."""
    import httpx
    headers = {"X-Api-Key": api_key} if api_key else {}
    try:
        resp = httpx.get(f"{registry_url}/providers", timeout=3.0, headers=headers)
        resp.raise_for_status()
        return resp.json()
    except (httpx.HTTPError, ValueError):
        return None


def _keyed_fetch(env: Mapping[str, str]) -> Callable[[str], list[dict[str, Any]] | None]:
    api_key = env.get("CONTEXT_SERVICE_API_KEY", "")
    return lambda registry_url: _fetch_providers_http(registry_url, api_key)


def _url_reachable_http(url: str) -> bool:
    """True when anything answers HTTP at url — 404 still proves a listener."""
    import httpx
    try:
        httpx.get(url, timeout=3.0)
        return True
    except httpx.HTTPError:
        return False


def probe_llm_provider(
    env: Mapping[str, str],
    fetch_providers: Callable[[str], list[dict[str, Any]] | None] | None = None,
    check_url: Callable[[str], bool] | None = None,
    fetch_registry: Fetch | None = None,
) -> ProbeResult:
    """Provider-agnostic LLM precondition — no vendor name or family is
    hardcoded here; the registry row is the only source of truth.

    Reads the default provider from the context-service registry. A default
    that declares a `base_url` (directly or via env_vars) is reachability-
    probed; there is no per-vendor branch — doctor does not know or guess
    what credential a base_url-less provider needs, so it fails generically
    and points the operator at the registry. Registry unreachable -> DEFER,
    not PASS or FAIL: doctor gates `factory dev`, which is what boots the
    registry, so a hard FAIL would deadlock first boot, and a bare PASS
    would be a Silent Fallback (claiming a health check that never ran).
    """
    registry_url = env.get("FACTORY_CONTEXT_SERVICE_URL", _DEFAULT_REGISTRY_URL).rstrip("/")
    providers = (fetch_providers or _keyed_fetch(env))(registry_url)
    if providers is None:
        return ProbeResult(
            name="llm_provider",
            status=ProbeStatus.DEFER,
            detail=f"provider registry not reachable at {registry_url} — "
                   "provider preconditions unchecked (expected before first "
                   "`factory dev`, which boots the registry) — deferred",
            remediation="",
        )
    bound = _bound_providers(providers, fetch_registry or keyed_fetch(env))
    if bound:
        return _bound_result(bound, providers, check_url or _url_reachable_http)
    default = next((p for p in providers if p.get("is_default")), None)
    if default is None:
        return ProbeResult(
            name="llm_provider",
            status=ProbeStatus.FAIL,
            detail="provider registry is reachable but has no default provider",
            remediation=f"Mark one provider as default: PUT {registry_url}/providers/<id> "
                        "with is_default=true, or use the frontend Agents → Providers page.",
        )
    return _endpoint_reachable_result(default, check_url or _url_reachable_http)


def _endpoint_reachable_result(
    provider: dict[str, Any], check_url: Callable[[str], bool]
) -> ProbeResult:
    provider_id = provider.get("id", "?")
    env_vars = provider.get("env_vars") or {}
    base_url = (provider.get("base_url")
                or env_vars.get("OPENAI_BASE_URL")
                or env_vars.get("OPENAI_HOST") or "")
    if not base_url:
        # DEFER, not FAIL: a CLI/OAuth-style provider legitimately has no HTTP
        # endpoint. Doctor never sensed this provider's health either way, and
        # reporting FAIL for "couldn't probe" would both contradict DEFER's
        # definition and block `factory dev` on a valid configuration.
        return ProbeResult(
            name="llm_provider",
            status=ProbeStatus.DEFER,
            detail=f"default provider '{provider_id}' declares no base_url; "
                   "doctor cannot probe this provider type",
            remediation="Verify the provider's credentials/runtime per its registry "
                        "row (providers with a base_url are probed automatically).",
        )
    if not check_url(base_url):
        return ProbeResult(
            name="llm_provider",
            status=ProbeStatus.FAIL,
            detail=f"default provider '{provider_id}' endpoint {base_url} is unreachable",
            remediation="Start your local model server (e.g. llama.cpp) or update the "
                        "provider's base_url in the registry.",
        )
    return ProbeResult(
        name="llm_provider",
        status=ProbeStatus.PASS,
        detail=f"default provider '{provider_id}' "
               f"({provider.get('agent_provider', '?')}) endpoint {base_url} reachable",
        remediation="",
    )


def bound_provider_ids(fetch_registry: Fetch) -> set[str]:
    """Provider ids some active agent is bound to; empty when none (or agents unreadable)."""
    reply = fetch_registry("/agent-definitions")
    if reply is None or reply.status != 200 or not isinstance(reply.body, list):
        return set()
    bindings = ((a.get("model_binding") or {}).get("provider_id") for a in reply.body if a.get("is_active", True))
    return {pid for pid in bindings if pid}


def _bound_providers(providers: list[dict[str, Any]], fetch_registry: Fetch) -> list[dict[str, Any]]:
    ids = bound_provider_ids(fetch_registry)
    return [p for p in providers if p.get("id") in ids]


def _is_keyed(provider: dict[str, Any]) -> bool:
    env_values = (provider.get("env_vars") or {}).values()
    return bool(provider.get("secret_refs")) or any(str(v).startswith("secret://") for v in env_values)


def _bound_result(bound: list[dict[str, Any]], providers: list[dict[str, Any]],
                  check_url: Callable[[str], bool]) -> ProbeResult:
    """A keyed provider is never probed from the control plane (secret custody is the worker's)."""
    probeable = [p for p in bound if not _is_keyed(p)]
    results = [_endpoint_reachable_result(p, check_url) for p in probeable]
    failed = [r for r in results if r.status is ProbeStatus.FAIL]
    if failed:
        return failed[0]
    names = ", ".join(p.get("id", "?") for p in bound)
    idle = [p.get("id", "?") for p in providers if p not in bound and p.get("is_default")]
    note = f"; default provider(s) {', '.join(idle)} not used by any agent, so not probed" if idle else ""
    return ProbeResult("llm_provider", ProbeStatus.PASS,
                       f"agents are bound to {names} (keyed providers are not probed){note}", "")
