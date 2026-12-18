"""Tracker #98 — Langfuse OTLP export failures were completely invisible.

Every span export was rejected 401 for the container's whole life (bad
credentials shadowed by a docker-compose config bug — see docker-compose.yml
comment on the factory-worker service). Nothing logged it: the underlying
OTel exporter's own per-batch ERROR was real but drowned out by repetition,
and "no credentials configured" logged nothing at all.

These tests prove the two distinct signals fire, and fire exactly once per
process rather than adding to the noise problem they exist to fix.
"""

from __future__ import annotations

import logging

import factory.observability as observability


def setup_function(_fn) -> None:
    observability.reset_client()


def test_get_client_warns_once_when_credentials_are_absent(monkeypatch, caplog):
    """Absent credentials is the deliberate no-tracing mode — surface it, once."""
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)

    with caplog.at_level("WARNING", logger="factory.observability"):
        assert observability.get_client() is None
        assert observability.get_client() is None  # second call must not repeat the warning

    unconfigured_warnings = [
        r for r in caplog.records if "LANGFUSE_PUBLIC_KEY" in r.message
    ]
    assert len(unconfigured_warnings) == 1


def test_export_rejection_sensor_fires_once_and_names_endpoint_and_status(caplog):
    """A 401 on the underlying OTLP exporter logger must raise a single,
    distinctive alarm naming the endpoint and status — and must not remove
    or alter the original per-batch ERROR it rides alongside."""
    otlp_logger = logging.getLogger(observability._OTLP_EXPORTER_LOGGER_NAME)
    sensor = observability._ExportRejectionSensor(base_url="http://langfuse:3000")
    otlp_logger.addHandler(sensor)
    try:
        with caplog.at_level("ERROR"):
            otlp_logger.error("Failed to export span batch code: 401, reason: Unauthorized")
            otlp_logger.error("Failed to export span batch code: 401, reason: Unauthorized")
    finally:
        otlp_logger.removeHandler(sensor)

    alarm_records = [
        r for r in caplog.records
        if r.name == "factory.observability" and "span export is failing" in r.message
    ]
    assert len(alarm_records) == 1
    alarm = alarm_records[0].getMessage()
    assert "http://langfuse:3000" in alarm
    assert "401" in alarm
    assert "rejected by the Langfuse server" in alarm

    # The original OTel per-batch log lines are untouched — both still present.
    original_records = [r for r in caplog.records if r.name == observability._OTLP_EXPORTER_LOGGER_NAME]
    assert len(original_records) == 2


def test_export_rejection_sensor_distinguishes_non_auth_failures():
    sensor = observability._ExportRejectionSensor(base_url="http://langfuse:3000")
    record = logging.LogRecord(
        name=observability._OTLP_EXPORTER_LOGGER_NAME,
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Failed to export span batch code: 503, reason: Service Unavailable",
        args=(),
        exc_info=None,
    )

    import logging as _logging

    captured: list[str] = []

    class _Capture(_logging.Handler):
        def emit(self, rec: _logging.LogRecord) -> None:
            captured.append(rec.getMessage())

    factory_logger = logging.getLogger("factory.observability")
    cap = _Capture()
    factory_logger.addHandler(cap)
    try:
        sensor.emit(record)
    finally:
        factory_logger.removeHandler(cap)

    assert len(captured) == 1
    assert "503" in captured[0]
    assert "rejected by the Langfuse server" not in captured[0]
