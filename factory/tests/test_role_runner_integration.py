"""Integration tests for run_role_with_schema — runs real PI against the fake model.

Skipped automatically if PI is not installed on PATH.

Tests cover:
- Happy path: submit_review tool call → typed ReviewerOutput returned.
- Retry: first response has no tool call, second calls submit_review → succeeds.
- Escalation: both attempts have no tool call → RoleOutputInvalid raised.
- Retry prompt content: the retry prompt includes the original error message.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from factory.tests.fake_model.server import ScriptedResponseServer, text_response, tool_call_response

_PI_AVAILABLE = shutil.which("pi") is not None

# The reviewer role declares unix_user: agent-reviewer. role_runner refuses to
# fall back silently when the user is missing — that's the production contract.
# The session-scoped `agent_users_available` fixture (factory/conftest.py)
# either creates the users via passwordless sudo or skips, so these tests
# always exercise the real isolation path when they do run.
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


def _approve_json() -> str:
    return json.dumps({
        "verdict": "approve",
        "summary": "No violations found in the diff.",
        "comments": [],
        "blocking_questions": [],
    })


def _approve_tool_call() -> dict:
    return tool_call_response("submit_review", {
        "verdict": "approve",
        "summary": "No violations found in the diff.",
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


# ── Happy path ────────────────────────────────────────────────────────────────

@pytest.mark.integration
def test_happy_path_returns_reviewer_output(tiny_repo, fake_model_server):
    """submit_review tool call on first attempt → typed ReviewerOutput returned."""
    fake_model_server.set_responses([_approve_tool_call()])
    from factory.schemas.reviewer_output import ReviewerOutput
    result = _run(tiny_repo, fake_model_server)
    assert isinstance(result, ReviewerOutput)
    assert result.verdict == "approve"
    assert result.summary


@pytest.mark.integration
def test_happy_path_with_request_changes(tiny_repo, fake_model_server):
    """request_changes tool call is parsed and returned correctly."""
    fake_model_server.set_responses([_request_changes_tool_call()])
    result = _run(tiny_repo, fake_model_server)
    assert result.verdict == "request_changes"
    assert len(result.comments) == 1
    assert result.comments[0].file == "src/app.py"


# ── Retry on invalid JSON ─────────────────────────────────────────────────────

@pytest.mark.integration
def test_retries_once_when_no_tool_call(tiny_repo, fake_model_server):
    """First response is plain prose (no tool call); second calls submit_review → succeeds."""
    fake_model_server.set_responses([
        text_response("I have reviewed the changes and found nothing wrong."),
        _approve_tool_call(),
    ])
    result = _run(tiny_repo, fake_model_server)
    assert result.verdict == "approve"


# ── Escalation ────────────────────────────────────────────────────────────────

@pytest.mark.integration
def test_raises_role_output_invalid_when_all_retries_exhausted(tiny_repo, fake_model_server):
    """Both attempts return invalid output → RoleOutputInvalid raised."""
    from factory.role_runner import RoleOutputInvalid

    fake_model_server.set_responses([
        text_response("not json at all"),
        text_response("still not json"),
    ])

    with pytest.raises(RoleOutputInvalid) as exc_info:
        _run(tiny_repo, fake_model_server)

    exc = exc_info.value
    assert exc.role_name == "reviewer"
    assert exc.attempts == 2  # max_retries=1 → 2 total attempts


# ── Retry prompt reaches the model ───────────────────────────────────────────

@pytest.mark.integration
def test_retry_prompt_contains_error_feedback(tmp_path, tiny_repo, fake_model_server):
    """On retry, the rendered task prompt contains the validation error so the model
    can correct its output. Verified by checking the artifact's rendered/task.md."""
    from factory.role_runner import run_role_with_schema
    from factory.schemas.reviewer_output import ReviewerOutput
    from factory.artifacts import ArtifactsSink

    # First call: invalid JSON.  Second call: valid JSON.
    fake_model_server.set_responses([
        text_response("not valid json"),
        text_response(_approve_json()),
    ])

    # Run with an artifact sink so we can inspect the rendered retry prompt.
    sink_first = ArtifactsSink.for_task("retry-prompt-attempt-1", "reviewer", base_dir=str(tmp_path))
    sink_retry = ArtifactsSink.for_task("retry-prompt-attempt-2", "reviewer", base_dir=str(tmp_path))

    # We can't inject per-attempt sinks directly, so verify via the recipe's
    # retry_message template variable instead: run manually.
    from factory.agents.backends.pi import run_pi
    from factory.role_runner import _env_for_fake_model, _retry_message

    env = _env_for_fake_model(fake_model_server.base_url)
    ws = str(tiny_repo)

    # First attempt — plain params.
    run_pi("reviewer.yaml", {"workspace": ws}, container_id=None, workspace=ws, env=env,
           artifacts_sink=sink_first)
    # Second attempt — with retry_message injected.
    fake_model_server.set_responses([text_response(_approve_json())])
    run_pi("reviewer.yaml",
           {"workspace": ws, "retry_message": _retry_message("no JSON found")},
           container_id=None, workspace=ws, env=env,
           artifacts_sink=sink_retry)

    first_task = (tmp_path / "retry-prompt-attempt-1" / "rendered" / "task.md").read_text()
    retry_task = (tmp_path / "retry-prompt-attempt-2" / "rendered" / "task.md").read_text()

    # The retry prompt must contain the error feedback; the first prompt must not.
    assert "CORRECTION REQUIRED" not in first_task
    assert "CORRECTION REQUIRED" in retry_task
    assert "no JSON found" in retry_task
