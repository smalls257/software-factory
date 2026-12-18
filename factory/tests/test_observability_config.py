"""Unit tests for configurable structured logging and Langfuse toggle."""

from __future__ import annotations

import json
import logging
import os
import sys
import types
from logging.handlers import RotatingFileHandler

import httpx
import pytest

from factory import observability
from factory.logging_config import (
    JsonLogFormatter,
    ObservabilityConfig,
    configure_worker_logging,
    load_runtime_observability,
    refresh_runtime_observability_if_due,
    reset_runtime_observability_state,
)


@pytest.fixture(autouse=True)
def _restore_root_logger_and_observability():
    root = logging.getLogger()
    orig_level = root.level
    orig_handlers = list(root.handlers)
    orig_filters = list(root.filters)
    observability.reset_client()
    yield
    for handler in list(root.handlers):
        if handler not in orig_handlers and not type(handler).__module__.startswith("_pytest"):
            root.removeHandler(handler)
            handler.close()
    for handler in orig_handlers:
        if handler not in root.handlers:
            root.addHandler(handler)
    root.filters[:] = orig_filters
    root.setLevel(orig_level)
    observability.reset_client()


def test_json_log_formatter_emits_single_line_json_with_extra_fields():
    formatter = JsonLogFormatter()
    test_logger = logging.getLogger("factory.test.json")
    record = test_logger.makeRecord(
        "factory.test.json",
        logging.INFO,
        __file__,
        42,
        "node completed",
        (),
        None,
        extra={"run_id": "run-123", "cycle": 2, "node_id": "coder"},
    )
    rendered = formatter.format(record)
    assert "\n" not in rendered
    parsed = json.loads(rendered)
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "factory.test.json"
    assert parsed["message"] == "node completed"
    assert parsed["run_id"] == "run-123"
    assert parsed["cycle"] == 2
    assert parsed["node_id"] == "coder"
    assert "timestamp" in parsed


def test_configure_worker_logging_sets_level_json_format_and_rotating_file(tmp_path):
    log_path = tmp_path / "logs" / "worker.log"
    cfg = ObservabilityConfig(
        log_level="DEBUG",
        log_format="json",
        log_to_file=True,
        log_file_path=str(log_path),
        log_retention_days=7,
    )
    configure_worker_logging(cfg)

    root = logging.getLogger()
    assert root.level == logging.DEBUG
    file_handlers = [h for h in root.handlers if isinstance(h, RotatingFileHandler)]
    assert len(file_handlers) == 1
    assert file_handlers[0].backupCount == 7

    test_logger = logging.getLogger("factory.test.file")
    test_logger.debug("file json event", extra={"run_id": "run-9", "cycle": 1, "node_id": "gate"})
    for h in file_handlers:
        h.flush()

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) >= 1
    parsed = json.loads(lines[-1])
    assert parsed["message"] == "file json event"
    assert parsed["run_id"] == "run-9"
    assert parsed["cycle"] == 1
    assert parsed["node_id"] == "gate"


def test_configure_worker_logging_preserves_secret_redaction(tmp_path):
    log_path = tmp_path / "redacted.log"
    observability.init_logging_redaction(["super-secret-token-xyz"])
    configure_worker_logging(
        ObservabilityConfig(log_format="text", log_to_file=True, log_file_path=str(log_path))
    )

    test_logger = logging.getLogger("factory.test.redact")
    test_logger.info("token=%s", "super-secret-token-xyz")
    for h in logging.getLogger().handlers:
        h.flush()

    contents = log_path.read_text(encoding="utf-8")
    assert "super-secret-token-xyz" not in contents
    assert "***REDACTED***" in contents


@pytest.mark.asyncio
async def test_load_runtime_observability_fetches_config_and_sets_langfuse_env(monkeypatch):
    monkeypatch.delenv("FACTORY_LOG_LEVEL", raising=False)
    monkeypatch.delenv("FACTORY_LOG_FORMAT", raising=False)
    monkeypatch.delenv("LANGFUSE_ENABLED", raising=False)
    monkeypatch.delenv("LANGFUSE_BASE_URL", raising=False)

    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/platform-settings/observability"
        captured_headers.update(dict(request.headers))
        return httpx.Response(
            200,
            json={
                "log_level": "DEBUG",
                "log_format": "json",
                "log_to_file": False,
                "langfuse_enabled": True,
                "langfuse_base_url": "http://lf.internal:3000",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        cfg = await load_runtime_observability(
            "http://context-service:8090",
            {"X-Api-Key": "secret-key"},
            client=client,
        )

    assert captured_headers["x-api-key"] == "secret-key"
    assert cfg.log_level == "DEBUG"
    assert cfg.log_format == "json"
    assert cfg.langfuse_enabled is True
    assert logging.getLogger().level == logging.DEBUG
    assert any(isinstance(h.formatter, JsonLogFormatter) for h in logging.getLogger().handlers)
    assert os.environ["LANGFUSE_ENABLED"] == "true"
    assert os.environ["LANGFUSE_BASE_URL"] == "http://lf.internal:3000"


@pytest.mark.asyncio
async def test_load_runtime_observability_env_vars_override_remote_settings(monkeypatch):
    monkeypatch.setenv("FACTORY_LOG_LEVEL", "WARNING")
    monkeypatch.setenv("FACTORY_LOG_FORMAT", "text")
    monkeypatch.setenv("LANGFUSE_ENABLED", "false")
    monkeypatch.delenv("LANGFUSE_BASE_URL", raising=False)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "log_level": "DEBUG",
                "log_format": "json",
                "langfuse_enabled": True,
                "langfuse_base_url": "http://lf.internal:3000",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        cfg = await load_runtime_observability("http://context-service:8090", {}, client=client)

    assert cfg.log_level == "WARNING"
    assert cfg.log_format == "text"
    assert cfg.langfuse_enabled is False
    assert logging.getLogger().level == logging.WARNING
    assert os.environ["LANGFUSE_ENABLED"] == "false"


@pytest.mark.asyncio
async def test_load_runtime_observability_falls_back_with_warning_on_error(monkeypatch, caplog):
    monkeypatch.delenv("FACTORY_LOG_LEVEL", raising=False)
    monkeypatch.delenv("FACTORY_LOG_FORMAT", raising=False)
    monkeypatch.delenv("LANGFUSE_ENABLED", raising=False)

    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable")

    with caplog.at_level(logging.WARNING, logger="factory.logging_config"):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            cfg = await load_runtime_observability("http://context-service:8090", {}, client=client)

    assert cfg.log_level == "INFO"
    assert cfg.langfuse_enabled is False
    assert os.environ["LANGFUSE_ENABLED"] == "false"
    assert any("Failed to load runtime observability settings" in r.message for r in caplog.records)


@pytest.mark.parametrize("disabled_value", ["false", "0", "no", "off", " FALSE "])
def test_langfuse_disabled_skips_client_logs_info_once_and_clears_trace_env(
    monkeypatch, caplog, disabled_value,
):
    monkeypatch.setenv("LANGFUSE_ENABLED", disabled_value)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-live")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-live")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://langfuse:3000")

    constructed: list[dict] = []

    class FakeLangfuse:
        def __init__(self, **kwargs):
            constructed.append(kwargs)

    fake_module = types.ModuleType("langfuse")
    fake_module.Langfuse = FakeLangfuse  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "langfuse", fake_module)

    assert observability.is_langfuse_enabled() is False
    with caplog.at_level(logging.INFO, logger="factory.observability"):
        assert observability.get_client() is None
        assert observability.get_client() is None

    assert constructed == []
    info_logs = [
        r for r in caplog.records
        if r.levelno == logging.INFO and "LANGFUSE_ENABLED=false" in r.message
    ]
    assert len(info_logs) == 1
    assert observability.agent_trace_env(session_id="sess-1") == {}


@pytest.mark.parametrize("enabled_value", ["true", "1", None])
def test_langfuse_enabled_preserves_client_and_trace_env(monkeypatch, enabled_value):
    if enabled_value is None:
        monkeypatch.delenv("LANGFUSE_ENABLED", raising=False)
    else:
        monkeypatch.setenv("LANGFUSE_ENABLED", enabled_value)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-live")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-live")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://langfuse:3000")

    constructed: list[dict] = []

    class FakeLangfuse:
        def __init__(self, **kwargs):
            constructed.append(kwargs)

    fake_module = types.ModuleType("langfuse")
    fake_module.Langfuse = FakeLangfuse  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "langfuse", fake_module)

    assert observability.is_langfuse_enabled() is True
    client = observability.get_client()
    assert isinstance(client, FakeLangfuse)
    assert len(constructed) == 1
    assert observability.agent_trace_env(session_id="sess-1") == {
        "LANGFUSE_INIT_PROJECT_PUBLIC_KEY": "pk-live",
        "LANGFUSE_INIT_PROJECT_SECRET_KEY": "sk-live",
        "LANGFUSE_HOST": "http://langfuse:3000",
        "LANGFUSE_INIT_SESSION_ID": "sess-1",
    }


@pytest.mark.asyncio
async def test_reload_propagates_calm_studio_toggle_without_self_clobbering_env(monkeypatch):
    for var in ("FACTORY_LOG_LEVEL", "FACTORY_LOG_FORMAT", "LANGFUSE_ENABLED", "LANGFUSE_BASE_URL"):
        monkeypatch.delenv(var, raising=False)
    reset_runtime_observability_state()

    remote_state = {
        "log_level": "INFO",
        "log_format": "text",
        "langfuse_enabled": False,
        "langfuse_base_url": "http://langfuse:3000",
    }

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=remote_state)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = await load_runtime_observability("http://context-service:8090", {}, client=client)
        assert first.langfuse_enabled is False
        assert os.environ["LANGFUSE_ENABLED"] == "false"

        remote_state.update({"log_level": "DEBUG", "log_format": "json", "langfuse_enabled": True})
        second = await load_runtime_observability("http://context-service:8090", {}, client=client)

    assert second.langfuse_enabled is True
    assert second.log_level == "DEBUG"
    assert second.log_format == "json"
    assert os.environ["LANGFUSE_ENABLED"] == "true"
    assert logging.getLogger().level == logging.DEBUG


@pytest.mark.asyncio
async def test_load_runtime_observability_resolves_named_env_secrets_and_redacts_secret_key(monkeypatch, tmp_path):
    for var in ("FACTORY_LOG_LEVEL", "FACTORY_LOG_FORMAT", "LANGFUSE_ENABLED"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CUSTOM_LF_PK", "pk-from-named-env")
    monkeypatch.setenv("CUSTOM_LF_SK", "sk-env-live-999")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "")
    log_path = tmp_path / "env-redact.log"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/platform-settings/observability"
        return httpx.Response(
            200,
            json={
                "log_level": "INFO",
                "log_format": "text",
                "log_to_file": True,
                "log_file_path": str(log_path),
                "langfuse_enabled": True,
                "langfuse_public_key_secret": "CUSTOM_LF_PK",
                "langfuse_secret_key_secret": "CUSTOM_LF_SK",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await load_runtime_observability(
            "http://context-service:8090",
            {"X-Api-Key": "ctx-worker-key"},
            client=client,
        )

    assert os.environ["LANGFUSE_PUBLIC_KEY"] == "pk-from-named-env"
    assert os.environ["LANGFUSE_SECRET_KEY"] == "sk-env-live-999"

    logging.getLogger("factory.test.env_secret").info("leaked=%s", "sk-env-live-999")
    for h in logging.getLogger().handlers:
        h.flush()
    rendered = log_path.read_text(encoding="utf-8")
    assert "sk-env-live-999" not in rendered
    assert "***REDACTED***" in rendered


@pytest.mark.asyncio
async def test_refresh_runtime_observability_if_due_honors_ttl(monkeypatch):
    for var in ("FACTORY_LOG_LEVEL", "FACTORY_LOG_FORMAT", "LANGFUSE_ENABLED"):
        monkeypatch.delenv(var, raising=False)
    reset_runtime_observability_state()

    clock = [100.0]
    monkeypatch.setattr("factory.logging_config.time.monotonic", lambda: clock[0])
    calls = 0
    level = ["INFO"]

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"log_level": level[0], "log_format": "text", "langfuse_enabled": False})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = await refresh_runtime_observability_if_due(
            "http://context-service:8090", {}, client=client, ttl_seconds=15.0,
        )
        assert calls == 1 and first is not None and first.log_level == "INFO"

        level[0] = "DEBUG"
        clock[0] = 110.0  # within 15s TTL
        cached = await refresh_runtime_observability_if_due(
            "http://context-service:8090", {}, client=client, ttl_seconds=15.0,
        )
        assert calls == 1 and cached is not None and cached.log_level == "INFO"

        clock[0] = 116.0  # past 15s TTL
        refreshed = await refresh_runtime_observability_if_due(
            "http://context-service:8090", {}, client=client, ttl_seconds=15.0,
        )
        assert calls == 2 and refreshed is not None and refreshed.log_level == "DEBUG"
