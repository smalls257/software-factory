"""D10: engine failures classified from recorded samples of both engines' error output."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from pydantic import BaseModel

from factory import role_runner, role_provider_retry
from factory.agents.backends._cli_stream import CliStreamAccumulator
from factory.agents.backends.pi import PIResult
from factory.engines.failure import classify_failure
from factory.engines.types import FailureKind

_SERVER_MESSAGE = "Jinja Exception: System message must be at the beginning."
_CLI_CODE = "[cli:unrecognized_model]"
_CLI_DIAGNOSTIC = _CLI_CODE + ' {"model":"local-model-Q6_K","query_source":"sdk"}'


class _Out(BaseModel):
    value: str


def _cli_result(is_error_text: str, returncode: int = 1) -> object:
    """Replays the stream the CLI engine wrote for a failed request."""
    event = {"type": "result", "subtype": "success", "is_error": True, "result": is_error_text}
    acc = CliStreamAccumulator()
    acc.feed_line(json.dumps({"type": "system", "subtype": "init"}) + "\n")
    acc.feed_line(json.dumps(event) + "\n")
    return acc.finalize(returncode=returncode, stderr_lines=[])


_INCIDENT_TEXT = f'API Error: 500 {{"error":{{"message":"{_SERVER_MESSAGE}"}}}} {_CLI_CODE}'

PERMANENT_SAMPLES = [
    ("cli", "error", [f"model_error: {_INCIDENT_TEXT}"], ""),
    ("cli", "error", ["auth_error: Invalid API key - please run login"], ""),
    ("cli", "error", [], "There's an issue with the selected model (x). It may not exist"),
    ("pi", "error", ["after 3 attempts: 404 model not found: qwen-x"], ""),
    ("pi", "error", ["after 1 attempts: 401 Unauthorized"], ""),
    ("pi", "error", ["after 2 attempts: 400 Bad Request: invalid_request_error"], ""),
]
TRANSIENT_SAMPLES = [
    ("cli", "error", ["provider_error: API Error: 503 Service Unavailable"], ""),
    ("cli", "error", ["rate_limit: API Error: 429 Too Many Requests"], ""),
    ("cli", "error", [], "connect ECONNREFUSED 192.168.1.20:8080"),
    ("pi", "error", ["after 3 attempts: Connection error."], ""),
    ("pi", "error", ["after 3 attempts: 502 Bad Gateway"], ""),
    ("pi", "timeout", [], ""),
    # Recorded 2026-12-16: the CLI prints this tag for every request to a local model, including
    # a run that made 109 turns; it is not a failure signal.
    ("cli", "max_turns", [], _CLI_DIAGNOSTIC),
    ("cli", "timeout", [], _CLI_DIAGNOSTIC),
    ("cli", "error", [], _CLI_DIAGNOSTIC),
    ("pi", "error", [], "something nobody has classified yet"),
]


@pytest.mark.parametrize(("engine", "status", "errors", "stderr"), PERMANENT_SAMPLES)
def test_a_failure_no_retry_can_fix_is_permanent(engine, status, errors, stderr):
    assert classify_failure(engine, status, errors, stderr) is FailureKind.PERMANENT


@pytest.mark.parametrize(("engine", "status", "errors", "stderr"), TRANSIENT_SAMPLES)
def test_an_outage_or_unknown_failure_stays_transient(engine, status, errors, stderr):
    assert classify_failure(engine, status, errors, stderr) is FailureKind.TRANSIENT


def test_the_stream_parser_tags_a_rejected_model_as_a_model_error():
    result = _cli_result(_INCIDENT_TEXT)
    assert result.provider_errors[0].startswith("model_error:")
    assert result.engine == "cli"


def _run_role(result, monkeypatch, attempts: int = 5):
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    monkeypatch.setattr(role_provider_retry, "_PROVIDER_RETRY_ATTEMPTS", attempts)
    sleeps: list[float] = []
    monkeypatch.setattr(role_provider_retry.time, "sleep", sleeps.append)
    cfg = {"recipe": "r", "max_retries": 1}
    with (
        patch("factory.role_runner._load_role_config", return_value=cfg),
        patch("factory.role_runner.run_pi", return_value=result) as run_pi,
    ):
        with pytest.raises(role_runner.AgentExecutionError) as exc_info:
            role_runner.run_role_with_schema("widget", {}, _Out, workspace="/ws", env={})
    return exc_info.value, run_pi.call_count, sleeps


def test_the_incident_is_one_attempt_carrying_the_engine_code_and_server_message(monkeypatch):
    error, calls, sleeps = _run_role(_cli_result(_INCIDENT_TEXT), monkeypatch)
    assert (calls, sleeps, error.attempts) == (1, [], 1)
    assert _CLI_CODE in str(error) and _SERVER_MESSAGE in error.last_error
    assert "unreachable" not in str(error).lower() + error.last_error.lower()


def test_a_503_is_retried_within_the_existing_budget(monkeypatch):
    down = PIResult(text="", tokens=0, status="error", returncode=1, raw_stderr="", provider_errors=["after 3 attempts: 503 Service Unavailable"])
    error, calls, sleeps = _run_role(down, monkeypatch, attempts=3)
    assert (calls, len(sleeps), error.attempts) == (3, 2, 3)
    assert "unreachable" in error.last_error


def test_a_connection_refusal_is_retried(monkeypatch):
    refused = PIResult(text="", tokens=0, status="error", returncode=1, raw_stderr="connect ECONNREFUSED 10.0.0.2:8080")
    _, calls, _ = _run_role(refused, monkeypatch, attempts=2)
    assert calls == 2


def test_the_cli_model_diagnostic_alone_is_not_a_model_error():
    result = _cli_result(_CLI_DIAGNOSTIC)
    assert not result.provider_errors[0].startswith("model_error:")


def test_a_run_that_hits_its_turn_limit_is_retried_without_blaming_the_network(monkeypatch):
    spent = PIResult(text="", tokens=900, status="max_turns", returncode=1, raw_stderr=_CLI_DIAGNOSTIC)
    error, calls, _ = _run_role(spent, monkeypatch, attempts=2)
    assert calls == 2
    assert "unreachable" not in error.last_error and "max_turns limit" in error.last_error
