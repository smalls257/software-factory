"""Integration tests for the test_writer PI extension.

Requires PI on PATH (skipped otherwise). The fake model is scripted to emit a
submit_test_report tool call; the extension handler writes the output file; the
Python runner reads it and validates against TestWriterOutput.

Tests:
- submit_test_report(done) → TestWriterOutput with status=done returned.
- submit_test_report(blocked) → TestWriterOutput with status=blocked returned.
- Plain text response (no tool call) → retries → escalates on second failure.
- Output file is cleaned up after a successful run.
- bash tool IS available (test_writer needs it to run dotnet test).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from factory.tests.fake_model.server import ScriptedResponseServer, text_response, tool_call_response

_PI_AVAILABLE = shutil.which("pi") is not None

pytestmark = [
    pytest.mark.skipif(
        not _PI_AVAILABLE,
        reason="PI coding agent not installed — install with: npm i -g @mariozechner/pi-coding-agent",
    ),
    pytest.mark.usefixtures("agent_users_available"),
    # Drives a real `pi` subprocess — must fail fast, not hang undetected
    # (see task #28 / test_role_runner_integration.py for the same rationale).
    pytest.mark.timeout(60),
]


def _done_tool_call() -> dict:
    return tool_call_response("submit_test_report", {
        "status": "done",
        "summary": "Wrote 2 tests for BookService: happy path and NotFound.",
        "files_changed": ["tests/BookService.Tests/BookServiceTests.cs"],
        "tests_added": 2,
    })


def _blocked_tool_call() -> dict:
    return tool_call_response("submit_test_report", {
        "status": "blocked",
        "summary": "Cannot write mockable tests — IBookService interface is missing.",
        "files_changed": [],
        "tests_added": 0,
        "blocker": "BookService has no IBookService interface. The coder must add it.",
    })


def _run(tiny_repo: Path, fake_model_server: ScriptedResponseServer):
    from factory.role_runner import run_role_with_schema
    from factory.schemas.test_writer_output import TestWriterOutput

    return run_role_with_schema(
        "test_writer",
        {"workspace": str(tiny_repo), "task": "Add GET /books/{id} endpoint"},
        TestWriterOutput,
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
    )


# ── Happy path via tool call ──────────────────────────────────────────────────

@pytest.mark.integration
def test_tool_call_done_returns_test_writer_output(tiny_repo, fake_model_server):
    """submit_test_report(done) → TestWriterOutput with status=done."""
    from factory.schemas.test_writer_output import TestWriterOutput

    fake_model_server.set_responses([_done_tool_call()])
    result = _run(tiny_repo, fake_model_server)

    assert isinstance(result, TestWriterOutput)
    assert result.status == "done"
    assert result.tests_added == 2
    assert result.summary


@pytest.mark.integration
def test_tool_call_blocked_returns_test_writer_output(tiny_repo, fake_model_server):
    """submit_test_report(blocked) → TestWriterOutput with status=blocked and blocker set."""
    fake_model_server.set_responses([_blocked_tool_call()])
    result = _run(tiny_repo, fake_model_server)

    assert result.status == "blocked"
    assert result.blocker
    assert "IBookService" in result.blocker


@pytest.mark.integration
def test_output_file_cleaned_up_after_success(tiny_repo, fake_model_server):
    """The .pi-output/test_writer.json handoff file is deleted after the runner reads it."""
    fake_model_server.set_responses([_done_tool_call()])
    _run(tiny_repo, fake_model_server)

    output_file = tiny_repo / ".pi-output" / "test_writer.json"
    assert not output_file.exists(), "handoff file should be cleaned up after successful run"


# ── Retry when tool is not called ─────────────────────────────────────────────

@pytest.mark.integration
def test_plain_text_triggers_retry_then_tool_call_succeeds(tiny_repo, fake_model_server):
    """First response: plain text. Second: valid tool call. → retries and succeeds."""
    fake_model_server.set_responses([
        text_response("I have written the tests."),
        _done_tool_call(),
    ])
    result = _run(tiny_repo, fake_model_server)
    assert result.status == "done"


@pytest.mark.integration
def test_no_tool_call_on_both_attempts_raises(tiny_repo, fake_model_server):
    """Both attempts emit plain text → RoleOutputInvalid raised after max_retries."""
    from factory.role_runner import RoleOutputInvalid

    fake_model_server.set_responses([
        text_response("Not calling the tool."),
        text_response("Still not calling it."),
    ])
    with pytest.raises(RoleOutputInvalid) as exc_info:
        _run(tiny_repo, fake_model_server)

    assert exc_info.value.role_name == "test_writer"
    assert exc_info.value.attempts == 2


# ── Tool capability: bash IS available ───────────────────────────────────────

@pytest.mark.integration
def test_bash_tool_available_to_test_writer(tiny_repo, fake_model_server):
    """test_writer has bash in its tool allowlist (needed to run dotnet test).
    When the fake model calls bash then submit_test_report, both succeed.
    """
    bash_call = tool_call_response("bash", {"command": "echo hello"})
    fake_model_server.set_responses([
        bash_call,
        _done_tool_call(),
    ])
    result = _run(tiny_repo, fake_model_server)
    assert result is not None
    assert result.status == "done"
