"""Postgres repository and health probe for platform-wide settings."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

from ..probe_target_policy import PinnedTransport, ProbeRefused, check_probe_url, operator_allowed_hosts

logger = logging.getLogger(__name__)

DEFAULT_LOOP_TEMPLATE_KEY = "default_loop_template"
OBSERVABILITY_SETTINGS_KEY = "observability"


def _langfuse_refusal(detail: str) -> LangfuseTestResult:
    return LangfuseTestResult(ok=False, status_code=None, detail=detail, checked_url="")


class ObservabilitySettings(BaseModel):
    """Platform-wide worker logging and Langfuse tracing configuration."""

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"
    log_to_file: bool = False
    log_file_path: str = "/tmp/factory-worker.log"
    log_retention_days: int = Field(default=14, ge=1)
    langfuse_enabled: bool = False
    langfuse_base_url: str = "http://langfuse:3000"
    langfuse_public_key_secret: str = "LANGFUSE_PUBLIC_KEY"
    langfuse_secret_key_secret: str = "LANGFUSE_SECRET_KEY"


class LangfuseTestResult(BaseModel):
    """Outcome of probing a Langfuse server endpoint."""

    ok: bool
    status_code: int | None
    detail: str
    checked_url: str


def _merge_observability_json(raw_value: str | None) -> ObservabilitySettings:
    defaults = ObservabilitySettings()
    if raw_value is None or not raw_value.strip():
        return defaults
    parsed = json.loads(raw_value)
    if not isinstance(parsed, dict):
        raise ValueError("Stored observability settings must be a JSON object")
    merged = defaults.model_dump()
    for key, value in parsed.items():
        if key in merged and value is not None:
            merged[key] = value
    return ObservabilitySettings.model_validate(merged)


async def _probe_langfuse_endpoints(
    client: httpx.AsyncClient,
    base_url: str,
) -> LangfuseTestResult:
    base = base_url.rstrip("/")
    health_url = f"{base}/api/public/health"
    traces_url = f"{base}/api/public/otel/v1/traces"
    try:
        health_resp = await client.get(health_url)
        if 200 <= health_resp.status_code < 300:
            return LangfuseTestResult(
                ok=True,
                status_code=health_resp.status_code,
                detail=f"Langfuse healthy (HTTP {health_resp.status_code})",
                checked_url=health_url,
            )
        if health_resp.status_code not in (404, 405):
            return LangfuseTestResult(
                ok=False,
                status_code=health_resp.status_code,
                detail=f"Langfuse health check returned HTTP {health_resp.status_code}",
                checked_url=health_url,
            )
        traces_resp = await client.post(traces_url, content=b"")
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Langfuse probe failed for %s: %s", health_url, exc, exc_info=True)
        return LangfuseTestResult(
            ok=False,
            status_code=None,
            detail=f"{type(exc).__name__}: {exc}",
            checked_url=health_url,
        )

    reachable = traces_resp.status_code < 500 and traces_resp.status_code != 404
    return LangfuseTestResult(
        ok=reachable,
        status_code=traces_resp.status_code,
        detail=f"Langfuse OTLP traces endpoint responded with HTTP {traces_resp.status_code}",
        checked_url=traces_url,
    )


class PlatformSettingsRepository:
    """Repository over the `platform_settings` key/value table."""

    def __init__(
        self,
        pool: Any,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._pool = pool
        self._http_client = http_client

    async def get_default_loop_template(self) -> str | None:
        logger.debug("get_default_loop_template: querying key=%s", DEFAULT_LOOP_TEMPLATE_KEY)
        row = await self._pool.fetchrow(
            "SELECT value FROM platform_settings WHERE key=$1",
            DEFAULT_LOOP_TEMPLATE_KEY,
        )
        return row["value"] if row else None

    async def set_default_loop_template(self, name: str | None) -> None:
        logger.debug("set_default_loop_template: key=%s name=%s", DEFAULT_LOOP_TEMPLATE_KEY, name)
        await self._pool.execute(
            """
            INSERT INTO platform_settings (key, value) VALUES ($1,$2)
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
            """,
            DEFAULT_LOOP_TEMPLATE_KEY,
            name,
        )

    async def get_observability(self) -> ObservabilitySettings:
        logger.debug("get_observability: querying key=%s", OBSERVABILITY_SETTINGS_KEY)
        row = await self._pool.fetchrow(
            "SELECT value FROM platform_settings WHERE key=$1",
            OBSERVABILITY_SETTINGS_KEY,
        )
        raw_value = row["value"] if row else None
        try:
            return _merge_observability_json(raw_value)
        except (ValueError, TypeError) as exc:
            logger.error(
                "Corrupt observability settings JSON in platform_settings: %s",
                exc,
                exc_info=True,
            )
            raise

    async def set_observability(self, settings: ObservabilitySettings) -> ObservabilitySettings:
        logger.debug("set_observability: persisting key=%s", OBSERVABILITY_SETTINGS_KEY)
        await self._pool.execute(
            """
            INSERT INTO platform_settings (key, value) VALUES ($1,$2)
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
            """,
            OBSERVABILITY_SETTINGS_KEY,
            settings.model_dump_json(),
        )
        return settings

    async def test_langfuse(self, base_url: str | None = None) -> LangfuseTestResult:
        target = (base_url or "").strip() or (await self.get_observability()).langfuse_base_url.strip()
        if not target:
            return _langfuse_refusal("No Langfuse base URL configured")
        if isinstance(verdict := await _verdict_for(target), ProbeRefused):
            return _langfuse_refusal(verdict.reason)
        logger.debug("test_langfuse: probing base_url=%s", target)
        if self._http_client is not None:
            return await _probe_langfuse_endpoints(self._http_client, target)
        # Connect to the address that was just checked, not to a second DNS answer.
        transport = _pinned_transport(target, verdict.addresses)
        async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
            return await _probe_langfuse_endpoints(client, target)


async def _verdict_for(target: str):
    # Resolving blocks; keep it off the event loop that serves every other request.
    return await asyncio.to_thread(check_probe_url, target, operator_allowed_hosts())


def _pinned_transport(target: str, addresses: tuple[str, ...]) -> PinnedTransport | None:
    host = urlsplit(target.strip()).hostname or ""
    # An empty tuple cannot reach here: check_probe_url refuses a name that did not resolve.
    if addresses == (host,):
        return None
    return PinnedTransport(host, addresses[0])
