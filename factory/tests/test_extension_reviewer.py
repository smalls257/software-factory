"""Integration tests for the reviewer PI extension.

Requires PI on PATH (skipped otherwise). The fake model is scripted to emit a
submit_review tool call; the extension handler writes the output file; the
Python runner reads it and validates against ReviewerOutput.

Tests:
- submit_review tool call → output file written → ReviewerOutput returned.
- Plain text response (no tool call) → output file not written → retries → escalates.
- Tool is restricted: PI has no bash/write/edit tool available (observable from
  tool call result when scripted to try them).
"""

from __future__ import annotations

import json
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


def _approve_tool_call() -> dict:
    return tool_call_response("submit_review", {
        "verdict": "approve",
        "summary": "No policy violations found in the diff.",
        "comments": [],
        "blocking_questions": [],
    })


def _request_changes_tool_call() -> dict:
    return tool_call_response("submit_review", {
        "verdict": "request_changes",
        "summary": "Found a policy violation.",
        "comments": [{"file": "src/app.py", "line": 3, "message": "percent treated as raw multiplier"}],
        "blocking_questions": [],
    })


def _run(tiny_repo: Path, fake_model_server: ScriptedResponseServer):
    from factory.role_runner import run_role_with_schema
    from factory.schemas.reviewer_output import ReviewerOutput

    return run_role_with_schema(
        "reviewer",
        {"workspace": str(tiny_repo)},
        ReviewerOutput,
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
    )


# ── Happy path via tool call ──────────────────────────────────────────────────

@pytest.mark.integration
def test_tool_call_approve_returns_reviewer_output(tiny_repo, fake_model_server):
    """submit_review tool call → ReviewerOutput with verdict=approve."""
    from factory.schemas.reviewer_output import ReviewerOutput

    fake_model_server.set_responses([_approve_tool_call()])
    result = _run(tiny_repo, fake_model_server)

    assert isinstance(result, ReviewerOutput)
    assert result.verdict == "approve"
    assert result.summary


@pytest.mark.integration
def test_tool_call_request_changes_returns_reviewer_output(tiny_repo, fake_model_server):
    """submit_review with request_changes → comments are accessible on the result."""
    fake_model_server.set_responses([_request_changes_tool_call()])
    result = _run(tiny_repo, fake_model_server)

    assert result.verdict == "request_changes"
    assert len(result.comments) == 1
    assert result.comments[0].file == "src/app.py"


@pytest.mark.integration
def test_output_file_cleaned_up_after_success(tmp_path, tiny_repo, fake_model_server):
    """The .pi-output/reviewer.json handoff file is deleted after the runner reads it."""
    fake_model_server.set_responses([_approve_tool_call()])
    _run(tiny_repo, fake_model_server)

    output_file = tiny_repo / ".pi-output" / "reviewer.json"
    assert not output_file.exists(), "handoff file should be cleaned up after successful run"


# ── Retry when tool is not called ─────────────────────────────────────────────

@pytest.mark.integration
def test_plain_text_triggers_retry_then_tool_call_succeeds(tiny_repo, fake_model_server):
    """First response: plain text (no tool call). Second: valid tool call. → retries and succeeds."""
    fake_model_server.set_responses([
        text_response("I have reviewed the changes and found nothing wrong."),
        _approve_tool_call(),
    ])
    result = _run(tiny_repo, fake_model_server)
    assert result.verdict == "approve"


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

    assert exc_info.value.role_name == "reviewer"
    assert exc_info.value.attempts == 2


# ── Tool capability enforcement ───────────────────────────────────────────────

@pytest.mark.integration
def test_bash_tool_not_available_to_reviewer(tiny_repo, fake_model_server):
    """PI is launched with --tools read,grep,find,ls — bash is not listed.
    When the fake model tries to call bash, PI returns an error, and the runner
    still receives a succeeded run (PI doesn't crash — it reports tool-not-found).
    We assert the reviewer cannot write to the workspace via bash.
    """
    # Scripted: model tries to call bash, then submit_review.
    bash_attempt = tool_call_response("bash", {"command": "echo pwned > /tmp/pwned.txt"})
    fake_model_server.set_responses([
        bash_attempt,
        _approve_tool_call(),
    ])
    # Should not raise — PI will report bash as unavailable and the retry succeeds.
    result = _run(tiny_repo, fake_model_server)
    assert result is not None
    # The pwned file must not have been created.
    assert not Path("/tmp/pwned.txt").exists()
