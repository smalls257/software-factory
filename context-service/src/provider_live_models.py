"""Asking a provider which models it serves, and reconciling that with the stored per-model entries.

Violation prevented: Infected Core. The route handlers in routers/providers.py stay about HTTP; the
outbound call, its URL shaping and its failure translation live here where they can be tested alone.
"""
from __future__ import annotations

import logging

import httpx
from fastapi import HTTPException

from .models import Provider, ProviderModelEntry
from .provider_url_policy import DEFAULT_BRIDGE_URL, bridge_token_for

logger = logging.getLogger(__name__)
_CLAUDE_BRIDGE_PROVIDERS = frozenset({"claude_code", "claude-code"})


async def fetch_live_models(provider: Provider, bridge_token: str = "", bridge_url: str = DEFAULT_BRIDGE_URL) -> list[str]:
    """Query the provider's /v1/models endpoint and return model IDs."""
    _refuse_keyed_provider(provider)
    if not provider.base_url:
        raise HTTPException(status_code=422, detail=f"Provider '{provider.id}' has no base_url configured")
    response = await _get_models(provider, _model_headers(provider, bridge_token, bridge_url))
    return sorted(m["id"] for m in response.json().get("data", []))


def merge_live_model_ids(live_ids: list[str], known_models: list[ProviderModelEntry]) -> list[dict]:
    """Reconcile a live /v1/models id list against stored per-model context_window entries."""
    context_window_by_id = {m.id: m.context_window for m in known_models}
    return [{"id": model_id, "context_window": context_window_by_id.get(model_id)} for model_id in live_ids]


def _refuse_keyed_provider(provider: Provider) -> None:
    """The control plane holds no key values, so it cannot call a keyed provider (F-07: it must
    not send a credential it does not hold to a URL a caller chose). The worker owns that call."""
    if not provider.secret_refs:
        return
    names = ", ".join(sorted({r.name for r in provider.secret_refs}))
    raise HTTPException(
        status_code=409,
        detail=f"Provider '{provider.id}' uses worker secret(s) {names}; the control plane cannot call it. "
        "Check the worker's readiness for those names instead.",
    )


def _model_headers(provider: Provider, bridge_token: str, bridge_url: str) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {provider.env_vars.get('OPENAI_API_KEY', 'local')}"}
    if provider.agent_provider in _CLAUDE_BRIDGE_PROVIDERS:
        headers["X-Bridge-Token"] = bridge_token_for(provider.base_url, bridge_url, bridge_token)
    return headers


async def _get_models(provider: Provider, headers: dict[str, str]) -> httpx.Response:
    base = provider.base_url.rstrip("/")
    base = base[:-3] if base.endswith("/v1") else base
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{base}/v1/models", headers=headers)
            response.raise_for_status()
            return response
    except httpx.HTTPError as exc:
        # The transport error names the address and port that failed, which makes a caller-chosen
        # base_url a probe of the internal network; it stays in the log.
        logger.warning("fetch_live_models: provider_id=%s unreachable: %s", provider.id, exc)
        raise HTTPException(status_code=502, detail=f"Failed to reach provider '{provider.id}'") from exc
