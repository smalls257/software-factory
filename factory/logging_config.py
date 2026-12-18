"""Configurable structured logging and runtime observability loader for factory workers."""

from __future__ import annotations

import logging
import os
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from factory import observability
from factory.log_extras_formatter import ExtrasFormatter, JsonLogFormatter, build_text_formatter

logger = logging.getLogger(__name__)

_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR"})
_LOG_FORMATS = frozenset({"text", "json"})
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})
_MAX_LOG_BYTES = 10 * 1024 * 1024
_MANAGED_ENV_WRITES: dict[str, str] = {}
_LAST_CONFIG: ObservabilityConfig | None = None
_LAST_REFRESH_MONOTONIC: float = 0.0
_BOOTSTRAPPED_CONTEXT_URL: str = ""

__all__ = [
    "ExtrasFormatter",
    "JsonLogFormatter",
    "ObservabilityConfig",
    "bootstrapped_context_url",
    "build_text_formatter",
    "configure_worker_logging",
    "load_runtime_observability",
    "refresh_runtime_observability_if_due",
    "reset_runtime_observability_state",
]


class ObservabilityConfig(BaseModel):
    """Worker logging and Langfuse runtime configuration."""

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"
    log_to_file: bool = False
    log_file_path: str = "/tmp/factory-worker.log"
    log_retention_days: int = Field(default=14, ge=1)
    langfuse_enabled: bool = False
    langfuse_base_url: str = "http://langfuse:3000"
    langfuse_public_key_secret: str = "LANGFUSE_PUBLIC_KEY"
    langfuse_secret_key_secret: str = "LANGFUSE_SECRET_KEY"


def _clear_managed_handlers(root: logging.Logger) -> None:
    for handler in list(root.handlers):
        # Preserve pytest's LogCaptureHandler so caplog assertions continue working in tests.
        if type(handler).__module__.startswith("_pytest"):
            continue
        root.removeHandler(handler)
        handler.close()


def _attach_root_filters(root: logging.Logger, handler: logging.Handler) -> None:
    # Handler-level filters also run for child-logger records that propagate up to root.
    for flt in root.filters:
        handler.addFilter(flt)


def configure_worker_logging(settings: ObservabilityConfig | None = None) -> ObservabilityConfig:
    """Configure root logger level, stream/file handlers, formatter, and redaction."""
    cfg = settings or ObservabilityConfig()
    root = logging.getLogger()
    root.setLevel(getattr(logging, cfg.log_level, logging.INFO))
    _clear_managed_handlers(root)
    observability.init_logging_redaction()

    formatter = JsonLogFormatter() if cfg.log_format == "json" else build_text_formatter()
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    _attach_root_filters(root, stream_handler)
    root.addHandler(stream_handler)

    if cfg.log_to_file and cfg.log_file_path:
        try:
            Path(cfg.log_file_path).parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                cfg.log_file_path, maxBytes=_MAX_LOG_BYTES,
                backupCount=max(1, cfg.log_retention_days), encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            _attach_root_filters(root, file_handler)
            root.addHandler(file_handler)
        except OSError:
            logger.warning(
                "Failed to open worker log file; continuing with stdout only",
                extra={"log_file_path": cfg.log_file_path}, exc_info=True,
            )
    return cfg


def reset_runtime_observability_state() -> None:
    """Clear managed env write ledger and refresh TTL state (used in tests)."""
    global _LAST_CONFIG, _LAST_REFRESH_MONOTONIC, _BOOTSTRAPPED_CONTEXT_URL
    _MANAGED_ENV_WRITES.clear()
    _LAST_CONFIG = None
    _LAST_REFRESH_MONOTONIC = 0.0
    _BOOTSTRAPPED_CONTEXT_URL = ""


def bootstrapped_context_url() -> str:
    """Return the context-service URL recorded when runtime observability booted."""
    return _BOOTSTRAPPED_CONTEXT_URL


def _effective_operator_env(key: str) -> str:
    current = os.environ.get(key)
    if current is None:
        _MANAGED_ENV_WRITES.pop(key, None)
        return ""
    if key in _MANAGED_ENV_WRITES:
        if current == _MANAGED_ENV_WRITES[key]:
            return ""
        _MANAGED_ENV_WRITES.pop(key, None)
    return current


def _apply_env_overrides(config: ObservabilityConfig) -> ObservabilityConfig:
    updates: dict[str, Any] = {}
    raw_level = _effective_operator_env("FACTORY_LOG_LEVEL").strip().upper()
    if raw_level:
        if raw_level in _LOG_LEVELS:
            updates["log_level"] = raw_level
        else:
            logger.warning("Ignoring invalid FACTORY_LOG_LEVEL", extra={"value": raw_level})
    raw_format = _effective_operator_env("FACTORY_LOG_FORMAT").strip().lower()
    if raw_format:
        if raw_format in _LOG_FORMATS:
            updates["log_format"] = raw_format
        else:
            logger.warning("Ignoring invalid FACTORY_LOG_FORMAT", extra={"value": raw_format})
    raw_langfuse = _effective_operator_env("LANGFUSE_ENABLED").strip().lower()
    if raw_langfuse:
        if raw_langfuse in _TRUTHY:
            updates["langfuse_enabled"] = True
        elif raw_langfuse in _FALSY:
            updates["langfuse_enabled"] = False
        else:
            logger.warning("Ignoring invalid LANGFUSE_ENABLED", extra={"value": raw_langfuse})
    return config.model_copy(update=updates) if updates else config


async def _fetch_observability_config(
    context_url: str, headers: dict[str, str], client: httpx.AsyncClient | None,
) -> tuple[ObservabilityConfig, bool]:
    base = context_url.strip().rstrip("/")
    if not base:
        return ObservabilityConfig(), False
    url = f"{base}/api/platform-settings/observability"
    try:
        if client is not None:
            resp = await client.get(url, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=5.0) as own_client:
                resp = await own_client.get(url, headers=headers)
        resp.raise_for_status()
        return ObservabilityConfig.model_validate(resp.json()), True
    except (httpx.HTTPError, ValueError):
        logger.warning(
            "Failed to load runtime observability settings; using defaults and env overrides",
            extra={"context_url": base}, exc_info=True,
        )
        return ObservabilityConfig(), False


def _sync_langfuse_env(
    config: ObservabilityConfig, *, fetched: bool, had_operator_langfuse: bool,
    public_key: str | None, secret_key: str | None,
) -> None:
    enabled_str = "true" if config.langfuse_enabled else "false"
    os.environ["LANGFUSE_ENABLED"] = enabled_str
    if not had_operator_langfuse:
        _MANAGED_ENV_WRITES["LANGFUSE_ENABLED"] = enabled_str
    if config.langfuse_base_url:
        if fetched:
            os.environ["LANGFUSE_BASE_URL"] = config.langfuse_base_url
        else:
            os.environ.setdefault("LANGFUSE_BASE_URL", config.langfuse_base_url)
    if public_key:
        os.environ["LANGFUSE_PUBLIC_KEY"] = public_key
    if secret_key:
        os.environ["LANGFUSE_SECRET_KEY"] = secret_key


def _resolve_langfuse_env_keys(config: ObservabilityConfig) -> tuple[str | None, str | None]:
    pub = (os.environ.get(config.langfuse_public_key_secret) or os.environ.get("LANGFUSE_PUBLIC_KEY") or "").strip()
    sec = (os.environ.get(config.langfuse_secret_key_secret) or os.environ.get("LANGFUSE_SECRET_KEY") or "").strip()
    return (pub or None), (sec or None)


async def load_runtime_observability(
    context_url: str, headers: dict[str, str] | None = None, *, client: httpx.AsyncClient | None = None,
) -> ObservabilityConfig:
    """Fetch runtime observability settings, apply env overrides, and configure logging/Langfuse."""
    global _LAST_CONFIG, _LAST_REFRESH_MONOTONIC, _BOOTSTRAPPED_CONTEXT_URL
    if context_url.strip():
        _BOOTSTRAPPED_CONTEXT_URL = context_url.strip()
    had_operator_langfuse = bool(_effective_operator_env("LANGFUSE_ENABLED").strip())
    base_config, fetched = await _fetch_observability_config(context_url, headers or {}, client)
    config = _apply_env_overrides(base_config)
    pub_key, sec_key = _resolve_langfuse_env_keys(config)
    if sec_key:
        observability.init_logging_redaction([sec_key])
    configure_worker_logging(config)
    _sync_langfuse_env(
        config, fetched=fetched, had_operator_langfuse=had_operator_langfuse,
        public_key=pub_key, secret_key=sec_key,
    )
    observability.reload_client()
    _LAST_CONFIG = config
    _LAST_REFRESH_MONOTONIC = time.monotonic()
    return config


async def refresh_runtime_observability_if_due(
    context_url: str, headers: dict[str, str] | None = None,
    *, client: httpx.AsyncClient | None = None, ttl_seconds: float = 15.0,
) -> ObservabilityConfig | None:
    """Reload runtime observability when `ttl_seconds` has elapsed since last load."""
    if not context_url.strip():
        return _LAST_CONFIG
    if _LAST_CONFIG is not None and (time.monotonic() - _LAST_REFRESH_MONOTONIC) < ttl_seconds:
        return _LAST_CONFIG
    return await load_runtime_observability(context_url, headers, client=client)
