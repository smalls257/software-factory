"""Integration tests for the coder PI extension.

Requires PI on PATH (skipped otherwise). The fake model is scripted to emit a
submit_coder_report tool call; the extension handler writes the output file; the
Python runner reads it and validates against CoderOutput.

Tests:
- submit_coder_report(done) → CoderOutput with status=done returned.
- submit_coder_report(cannot_proceed) → CoderOutput with status=cannot_proceed returned.
- Plain text response (no tool call) → retries → escalates on second failure.
- Output file is cleaned up after a successful run.
- bash tool IS available (coder needs it to run dotnet build/format).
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
    # These tests drive a real `pi` subprocess. A future defect anywhere in the
    # kill path (isolation misconfig, a new silent-swallow) must surface as a
    # RED test within minutes, not as an orphaned process discovered hours
    # later (task #28: prior hangs ran 20-34 minutes before being killed).
    pytest.mark.timeout(60),
]


def _done_tool_call() -> dict:
    return tool_call_response("submit_coder_report", {
        "status": "done",
        "summary": "Implemented GET /books/{id} with BookService and IBookService interface.",
        "files_changed": [
            "src/Controllers/BooksController.cs",
            "src/Services/IBookService.cs",
            "src/Services/BookService.cs",
        ],
    })


def _missing_summary_tool_call() -> dict:
    """The exact production failure from run 7ac936b6: the tool IS called, but
    a required field is omitted. Distinct from `text_response` (tool never
    called) — this is AJV/schema enforcement failing silently at the tool
    boundary, not the model refusing to use the tool at all.
    """
    return tool_call_response("submit_coder_report", {
        "status": "done",
        "files_changed": ["src/Controllers/BooksController.cs"],
    })


def _cannot_proceed_tool_call() -> dict:
    return tool_call_response("submit_coder_report", {
        "status": "cannot_proceed",
        "summary": "Cannot resolve the task — BookRepository referenced but not defined.",
        "files_changed": [],
        "blocker": "BookRepository is referenced in the task but does not exist in the codebase.",
    })


def _run(tiny_repo: Path, fake_model_server: ScriptedResponseServer):
    from factory.role_runner import run_role_with_schema
    from factory.schemas.coder_output import CoderOutput

    return run_role_with_schema(
        "coder",
        {"workspace": str(tiny_repo), "task": "Add GET /books/{id} endpoint"},
        CoderOutput,
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
    )


# ── Happy path via tool call ──────────────────────────────────────────────────

@pytest.mark.integration
def test_tool_call_done_returns_coder_output(tiny_repo, fake_model_server):
    """submit_coder_report(done) → CoderOutput with status=done."""
    from factory.schemas.coder_output import CoderOutput

    fake_model_server.set_responses([_done_tool_call()])
    result = _run(tiny_repo, fake_model_server)

    assert isinstance(result, CoderOutput)
    assert result.status == "done"
    assert result.summary
    assert len(result.files_changed) == 3


@pytest.mark.integration
def test_tool_call_cannot_proceed_returns_coder_output(tiny_repo, fake_model_server):
    """submit_coder_report(cannot_proceed) → CoderOutput with blocker set."""
    fake_model_server.set_responses([_cannot_proceed_tool_call()])
    result = _run(tiny_repo, fake_model_server)

    assert result.status == "cannot_proceed"
    assert result.blocker
    assert "BookRepository" in result.blocker


@pytest.mark.integration
def test_output_file_cleaned_up_after_success(tiny_repo, fake_model_server):
    """The .pi-output/coder.json handoff file is deleted after the runner reads it."""
    fake_model_server.set_responses([_done_tool_call()])
    _run(tiny_repo, fake_model_server)

    output_file = tiny_repo / ".pi-output" / "coder.json"
    assert not output_file.exists(), "handoff file should be cleaned up after successful run"


# ── Retry when tool is not called ─────────────────────────────────────────────

@pytest.mark.integration
def test_plain_text_triggers_retry_then_tool_call_succeeds(tiny_repo, fake_model_server):
    """First response: plain text. Second: valid tool call. → retries and succeeds."""
    fake_model_server.set_responses([
        text_response("I have implemented the endpoint."),
        _done_tool_call(),
    ])
    result = _run(tiny_repo, fake_model_server)
    assert result.status == "done"


@pytest.mark.integration
def test_tool_call_missing_summary_retries_then_succeeds(tiny_repo, fake_model_server):
    """First tool call omits `summary` (fails CoderOutput validation even though
    the tool was called); second call is complete → retries and succeeds."""
    fake_model_server.set_responses([
        _missing_summary_tool_call(),
        _done_tool_call(),
    ])
    result = _run(tiny_repo, fake_model_server)
    assert result.status == "done"


@pytest.mark.integration
def test_tool_call_missing_summary_on_both_attempts_raises(tiny_repo, fake_model_server):
    """A tool call missing `summary` on every attempt escalates with the field
    name and the offending payload preserved in the error — not silently
    destroyed (D2)."""
    from factory.role_runner import RoleOutputInvalid

    fake_model_server.set_responses([
        _missing_summary_tool_call(),
        _missing_summary_tool_call(),
    ])
    with pytest.raises(RoleOutputInvalid) as exc_info:
        _run(tiny_repo, fake_model_server)

    exc = exc_info.value
    assert exc.attempts == 2
    assert "summary" in exc.last_error
    assert "BooksController.cs" in exc.last_error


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

    assert exc_info.value.role_name == "coder"
    assert exc_info.value.attempts == 2


# ── Tool capability: bash IS available ───────────────────────────────────────

@pytest.mark.integration
def test_bash_tool_available_to_coder(tiny_repo, fake_model_server):
    """Coder has bash in its tool allowlist (needed for dotnet build/format).
    When the fake model calls bash then submit_coder_report, both succeed.
    """
    bash_call = tool_call_response("bash", {"command": "echo hello"})
    fake_model_server.set_responses([
        bash_call,
        _done_tool_call(),
    ])
    result = _run(tiny_repo, fake_model_server)
    assert result is not None
    assert result.status == "done"
