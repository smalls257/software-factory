"""HTTP adapter probing provider authentication and host bridge reachability."""

from __future__ import annotations

import logging
import os

import httpx

from ..models import Provider, ProviderAuthStatus
from ..provider_url_policy import DEFAULT_BRIDGE_URL, bridge_token_for

_CLAUDE_AGENT_PROVIDERS = frozenset({"claude_code", "claude-code"})


def _status_from_health(provider: Provider, payload: dict) -> ProviderAuthStatus:
    cli_ok = bool(payload.get("connected")) or payload.get("status") == "ok"
    version = payload.get("version") if isinstance(payload.get("version"), str) else None
    return _claude_status(provider, reachable=True, cli_installed=cli_ok, version=version)


class HttpProviderAuthProbe:
    """Probes local host Claude bridge or inspects configured provider credentials."""

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        bridge_token: str | None = None,
        bridge_url: str = DEFAULT_BRIDGE_URL,
        logger: logging.Logger | None = None,
    ) -> None:
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=3.0)
        self._bridge_token = bridge_token
        self._bridge_url = bridge_url
        self._logger = logger or logging.getLogger(__name__)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def probe_auth_status(self, provider: Provider) -> ProviderAuthStatus:
        self._logger.debug(
            "probe_auth_status: provider_id=%s agent_provider=%s",
            provider.id,
            provider.agent_provider,
        )
        if provider.agent_provider in _CLAUDE_AGENT_PROVIDERS:
            return await self._probe_claude_bridge(provider)
        return self._inspect_standard_provider(provider)

    async def _probe_claude_bridge(self, provider: Provider) -> ProviderAuthStatus:
        base_url = (provider.base_url or self._bridge_url).rstrip("/")
        # The token goes only to the configured bridge; a repointed provider is probed without it.
        token = bridge_token_for(base_url, self._bridge_url, self._resolve_bridge_token())
        try:
            resp = await self._client.get(
                f"{base_url}/v1/health",
                headers={"X-Bridge-Token": token},
            )
        except httpx.HTTPError:
            self._logger.error(
                "probe_auth_status: failed reaching claude bridge provider_id=%s url=%s",
                provider.id,
                base_url,
                exc_info=True,
            )
            return _claude_status(provider, reachable=False, cli_installed=False, version=None)

        if resp.status_code != 200:
            self._logger.warning(
                "probe_auth_status: bridge non-200 status=%d provider_id=%s",
                resp.status_code,
                provider.id,
            )
            return _claude_status(provider, reachable=False, cli_installed=False, version=None)

        return _status_from_health(provider, resp.json())

    def _inspect_standard_provider(self, provider: Provider) -> ProviderAuthStatus:
        has_base = bool(provider.base_url)
        has_secret = any(
            bool(val)
            for key, val in provider.env_vars.items()
            if "KEY" in key.upper() or "TOKEN" in key.upper()
        )
        auth_mode = str(
            provider.env_vars.get("FACTORY_AUTH_MODE")
            or ("api_key" if has_secret else "endpoint")
        )
        return ProviderAuthStatus(
            provider_id=provider.id,
            auth_mode=auth_mode,
            bridge_reachable=False,
            cli_installed=False,
            version=None,
            codespaces_sso_ready=False,
            has_base_url=has_base,
            has_credentials=bool(has_secret or has_base),
        )

    def _resolve_bridge_token(self) -> str:
        return os.environ.get("HOST_CLI_BRIDGE_TOKEN") or self._bridge_token or ""


def _claude_status(
    provider: Provider,
    *,
    reachable: bool,
    cli_installed: bool,
    version: str | None,
) -> ProviderAuthStatus:
    return ProviderAuthStatus(
        provider_id=provider.id,
        auth_mode="ambient_sso",
        bridge_reachable=reachable,
        cli_installed=cli_installed,
        version=version,
        codespaces_sso_ready=True,
        has_base_url=bool(provider.base_url),
        has_credentials=True,
    )
