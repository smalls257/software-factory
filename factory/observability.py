"""Langfuse observability helpers (Langfuse v4)."""

from __future__ import annotations

import logging
import os
import re
from contextlib import contextmanager, nullcontext
from typing import Any

logger = logging.getLogger(__name__)

# Name OTel's own exporter logger assigns to itself — it already logs one
# ERROR per failed span batch ("Failed to export span batch code: 401,
# reason: Unauthorized"). That per-batch log is correct but easy to miss or
# filter as noise once it repeats on every export. _ExportRejectionSensor
# below rides alongside it (never replaces or filters it) and raises a
# single, distinctive alarm the first time export fails.
_OTLP_EXPORTER_LOGGER_NAME = "opentelemetry.exporter.otlp.proto.http.trace_exporter"


def init_logging_redaction(resolved_plaintexts: list[str] | None = None) -> None:
    """Install the log redaction filter on the root logger.

    Called during factory worker bootstrap to register known plaintext secrets
    for redaction. In the happy path (orchestrator never holds plaintext), this
    filter is a no-op and the list is empty. It exists for defense-in-depth
    if a future code path accidentally resolves plaintext in-process.
    """
    if resolved_plaintexts is None:
        resolved_plaintexts = []

    from factory.secrets.redaction import install_redaction_filter

    install_redaction_filter(logging.getLogger(), secret_values=resolved_plaintexts)

# Module-level singleton so all helpers share one client
_client: Any = None
# Each of these fires at most once per process — see the docstrings on
# _warn_tracing_unconfigured and _ExportRejectionSensor for why "once" is the
# right cadence (startup/first-failure, not per span).
_unconfigured_logged = False
_disabled_logged = False
_LANGFUSE_DISABLED_VALUES = frozenset({"0", "false", "no", "off"})


def is_langfuse_enabled() -> bool:
    """Return False when LANGFUSE_ENABLED explicitly disables tracing."""
    raw = os.environ.get("LANGFUSE_ENABLED", "").strip().lower()
    return raw not in _LANGFUSE_DISABLED_VALUES


def _log_tracing_disabled() -> None:
    """Log once per process that tracing was explicitly disabled via LANGFUSE_ENABLED."""
    global _disabled_logged
    if _disabled_logged:
        return
    _disabled_logged = True
    logger.info("Langfuse tracing disabled: LANGFUSE_ENABLED=false — skipping client initialization.")


def get_client() -> Any | None:
    """Return a shared Langfuse client, initialised from env vars.

    Every activity runs in its own process with its own client (see
    observe_span's docstring), so "no client" is either the deliberate
    no-tracing mode (credentials absent — logged once as a WARNING so an
    operator can tell tracing is off on purpose) or a client whose spans are
    being generated but rejected by the server (surfaced separately, once,
    by _ExportRejectionSensor when the first export actually fails — that
    is a different operator action than "set the credentials").
    """
    global _client
    if not is_langfuse_enabled():
        _log_tracing_disabled()
        return None
    if _client is not None:
        return _client

    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY")
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY")
    if not (public_key and secret_key):
        _warn_tracing_unconfigured()
        return None

    try:
        from langfuse import Langfuse

        base_url = (
            os.environ.get("LANGFUSE_BASE_URL")
            or os.environ.get("LANGFUSE_HOST")
            or "http://localhost:3000"
        )
        timeout = int(os.environ.get("LANGFUSE_TIMEOUT", 5))

        _client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            base_url=base_url,
            timeout=timeout,
            should_export_span=lambda span: True,  # export all spans, not just gen_ai.*
        )
        _install_export_rejection_sensor(base_url)
        return _client
    except Exception as exc:
        # Best-effort telemetry: a Langfuse outage or bad config must not fail
        # a coding run. Loud at WARNING so the missing tracing is visible.
        logger.warning("Langfuse client init failed; continuing without tracing: %s", exc, exc_info=True)
        return None


def _warn_tracing_unconfigured() -> None:
    """Log once per process that tracing is off because no credentials are set.

    "Not configured" and "configured and rejected" are different operator
    actions (set the credentials vs. fix the credentials) — this covers only
    the former. Fires once per process, not once per get_client() call, since
    every node/activity in this process would otherwise repeat it.
    """
    global _unconfigured_logged
    if _unconfigured_logged:
        return
    _unconfigured_logged = True
    logger.warning(
        "Langfuse tracing disabled: LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY "
        "are not set — spans will not be exported. Set both to enable tracing."
    )


def _emit_from_inside_a_handler(message: str, *args: object) -> None:
    """Log an ERROR from within a logging handler's emit(), where logger.error() is mute.

    CPython 3.13 (gh-113570) added a re-entrancy guard: Logger._tls is a class
    attribute, so while ANY logger on this thread is handling a record, every
    logging call is dropped with no trace. A sensor that speaks from inside a
    handler is exactly the case that guard silences, so logger.error() here
    would no-op on 3.13+ and the alarm would vanish precisely when it fires.
    Building the record and handing it to callHandlers() keeps propagation,
    filters and formatting while stepping around the guard.

    getEffectiveLevel() rather than isEnabledFor(): isEnabledFor consults the
    same guard and answers False for every call made from inside a handler.
    """
    if logger.getEffectiveLevel() > logging.ERROR:
        return
    record = logger.makeRecord(
        logger.name, logging.ERROR, __file__, 0, message, args, None
    )
    logger.callHandlers(record)


class _ExportRejectionSensor(logging.Handler):
    """Escalate the first OTLP span-export failure to one unmissable log line.

    The OTel exporter already logs an ERROR per failed batch — accurate but
    the kind of repeated, identical line the next engineer filters out as
    noise (that filtering is the defect this class exists to prevent, so it
    must never suppress that log — only add to it). This handler rides
    alongside it: it does not change propagation or remove the original
    record, it just also raises a single, distinctive alarm the first time
    export fails, naming the endpoint and status so "configured and
    rejected" (401/403 — bad credentials) reads differently from any other
    transport failure.
    """

    _STATUS_RE = re.compile(r"code:\s*(\d+)")

    def __init__(self, base_url: str) -> None:
        super().__init__(level=logging.ERROR)
        self._base_url = base_url
        self._fired = False

    def emit(self, record: logging.LogRecord) -> None:
        if self._fired:
            return
        self._fired = True
        message = record.getMessage()
        match = self._STATUS_RE.search(message)
        status = match.group(1) if match else "unknown"
        reason = (
            "credentials are configured but rejected by the Langfuse server"
            if status in ("401", "403")
            else f"export failed with status {status}"
        )
        _emit_from_inside_a_handler(
            "Langfuse span export is failing: %s (endpoint=%s, status=%s). "
            "Every span since worker startup has been discarded. If this is "
            "401/403, verify LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY match "
            "a project on this Langfuse instance — this will not be repeated "
            "even though the underlying export keeps failing.",
            reason, self._base_url, status,
        )
        _detach_export_rejection_sensor(self)


_export_sensor: "_ExportRejectionSensor | None" = None


def _install_export_rejection_sensor(base_url: str) -> None:
    """Attach a one-shot alarm to OTel's exporter logger for this process.

    Installing replaces any sensor already attached. OTel's exporter logger
    outlives every client, so an install with no matching detach leaks a live
    handler onto a global logger -- one per client construction, each firing
    its own alarm with its own stale base_url into whoever logs next.
    """
    global _export_sensor
    _detach_export_rejection_sensor()
    _export_sensor = _ExportRejectionSensor(base_url)
    logging.getLogger(_OTLP_EXPORTER_LOGGER_NAME).addHandler(_export_sensor)


def _detach_export_rejection_sensor(sensor: "_ExportRejectionSensor | None" = None) -> None:
    """Remove the installed sensor (or the given one) from the exporter logger."""
    global _export_sensor
    target = sensor or _export_sensor
    if target is None:
        return
    logging.getLogger(_OTLP_EXPORTER_LOGGER_NAME).removeHandler(target)
    if target is _export_sensor:
        _export_sensor = None


def reload_client() -> None:
    """Clear the cached Langfuse client so updated runtime settings take effect."""
    global _client, _unconfigured_logged, _disabled_logged
    _client = None
    _unconfigured_logged = False
    _disabled_logged = False
    _detach_export_rejection_sensor()


def reset_client() -> None:
    """Reset the singleton and runtime observability state — useful in tests."""
    import sys

    reload_client()
    logging_cfg = sys.modules.get("factory.logging_config")
    if logging_cfg is not None and hasattr(logging_cfg, "reset_runtime_observability_state"):
        logging_cfg.reset_runtime_observability_state()


def score_trace(name: str, value: float | bool | int, trace_id: str | None = None) -> None:
    """Emit a score.

    If called inside a start_as_current_observation context, attaches to the
    current trace via score_current_trace(). Falls back to create_score() when
    a trace_id is supplied explicitly (e.g. from finalize_trace).
    """
    client = get_client()
    if not client:
        return
    try:
        if trace_id:
            client.create_score(trace_id=trace_id, name=name, value=float(value))
        else:
            client.score_current_trace(name=name, value=float(value))
    except Exception as exc:
        # Best-effort telemetry: a scoring call failing must not fail the run.
        logger.warning("Failed to emit score %s: %s", name, exc, exc_info=True)


def observe_span(
    name: str,
    as_type: str = "span",
    *,
    metadata: dict | None = None,
    input: Any = None,
    session_id: str | None = None,
):
    """Context manager that creates a child span using the shared Langfuse client.

    Use this instead of @observe so spans are always children of the factory-run
    trace rather than attaching to the separate module-level Langfuse singleton.
    metadata and input are forwarded to Langfuse for richer tracing.

    session_id: Pass on top-level spans so the Langfuse trace record keeps its
    session association across worker cycle steps.
    """
    client = get_client()
    if not client:
        return nullcontext()
    kwargs: dict[str, Any] = {}
    if metadata is not None:
        kwargs["metadata"] = metadata
    if input is not None:
        kwargs["input"] = input
    obs_cm = client.start_as_current_observation(name=name, as_type=as_type, **kwargs)
    if not session_id:
        return obs_cm
    # Langfuse 4.x: trace attributes (session_id) propagate via a separate
    # context manager — wrap the observation so the session sticks.
    from langfuse import propagate_attributes

    @contextmanager
    def _wrapped() -> Any:
        with propagate_attributes(session_id=session_id):
            with obs_cm as obs:
                yield obs

    return _wrapped()


def agent_trace_env(session_id: str | None = None) -> dict[str, str]:
    """Return env vars so PI's Langfuse integration points to the same instance.

    PI uses LANGFUSE_INIT_PROJECT_* and LANGFUSE_HOST rather than the factory's
    LANGFUSE_PUBLIC_KEY / LANGFUSE_BASE_URL naming. Pass session_id so both
    the factory trace and the agent trace land in the same Langfuse session.
    """
    if not is_langfuse_enabled():
        return {}
    env: dict[str, str] = {}

    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY")
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY")
    host = os.environ.get("LANGFUSE_BASE_URL") or os.environ.get("LANGFUSE_HOST")

    if public_key:
        env["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"] = public_key
    if secret_key:
        env["LANGFUSE_INIT_PROJECT_SECRET_KEY"] = secret_key
    if host:
        env["LANGFUSE_HOST"] = host
    if session_id:
        env["LANGFUSE_INIT_SESSION_ID"] = session_id

    return env


def extract_traceparent() -> str | None:
    """Extract W3C traceparent from the current OTel context.

    Call this inside a start_as_current_observation block to capture the
    parent context so it can be serialised into state and restored later.
    """
    try:
        from opentelemetry import propagate
        carrier: dict[str, str] = {}
        propagate.inject(carrier)
        return carrier.get("traceparent")
    except Exception as exc:
        # Best-effort telemetry: a trace-context extraction failure must not
        # fail the run — it just means the child span won't be linked.
        logger.warning("Failed to extract traceparent from OTel context: %s", exc, exc_info=True)
        return None


@contextmanager
def restore_trace_context(traceparent: str | None):
    """Restore OTel context from a W3C traceparent string.

    Used by the cycle node executor to re-attach child spans to the root trace
    created during cycle setup. The except clause covers SETUP only — body
    exceptions must propagate, otherwise @contextmanager raises "generator
    didn't stop after throw()" and masks the real failure.
    """
    if not traceparent:
        yield
        return
    try:
        from opentelemetry import propagate, context as otel_context
        ctx = propagate.extract({"traceparent": traceparent})
        token = otel_context.attach(ctx)
    except Exception as exc:
        # Best-effort telemetry: a malformed traceparent must not fail the
        # activity — it just runs untraced instead of as a linked child span.
        logger.warning("Failed to restore OTel trace context; continuing untraced: %s", exc, exc_info=True)
        yield
        return
    try:
        yield
    finally:
        otel_context.detach(token)


def finalize_trace(state: Any) -> None:
    """Update trace output and emit aggregate scores at workflow end."""
    client = get_client()
    if not client:
        return

    trace_id = state.get("trace_id")

    try:
        client.update_current_span(
            output={
                "status": state.get("status"),
                "pr_url": state.get("pr_url"),
                "attempt": state.get("attempt", 1),
                "total_duration_ms": state.get("total_duration_ms", 0),
            }
        )
    except Exception as exc:
        # Best-effort telemetry: an outside-of-context or transport failure
        # here must not fail the run's finalize step.
        logger.warning("Failed to update Langfuse span output; continuing: %s", exc, exc_info=True)

    # Aggregate scores — use create_score with explicit trace_id as fallback
    first_attempt_ok = state.get("attempt", 1) == 1 and state.get("status") == "completed"
    score_trace("first_attempt_success", float(first_attempt_ok), trace_id=trace_id)
    score_trace("total_attempts", state.get("attempt", 1), trace_id=trace_id)

    findings = state.get("review_findings") or []
    if findings is not None:
        score_trace("finding_count", len(findings), trace_id=trace_id)

    import threading

    def _flush():
        try:
            import time
            time.sleep(2)
            client.flush()
        except Exception as exc:
            # Best-effort telemetry: a flush failure on this daemon thread
            # must not affect the run, which has already completed.
            logger.warning("Langfuse flush failed (non-critical): %s", exc, exc_info=True)

    threading.Thread(target=_flush, daemon=True).start()
