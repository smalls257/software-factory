"""Unit tests for role_runner — no PI subprocess, no fake model.

Covers the pure-Python helpers: JSON extraction, schema validation,
retry-message construction, and RoleOutputInvalid error shape.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from factory.role_runner import (
    RoleOutputInvalid,
    _extract_json,
    _parse_and_validate,
    _read_output,
    _retry_message,
)
from factory.schemas.coder_output import CoderOutput
from factory.schemas.reviewer_output import ReviewerOutput


# ── _extract_json ─────────────────────────────────────────────────────────────

def test_extract_json_plain_object():
    result = _extract_json('{"verdict": "approve", "summary": "ok"}')
    assert result == {"verdict": "approve", "summary": "ok"}


def test_extract_json_with_prose_prefix():
    text = "I have reviewed the changes.\n\n{\"verdict\": \"approve\", \"summary\": \"good\"}"
    result = _extract_json(text)
    assert result["verdict"] == "approve"


def test_extract_json_returns_none_for_empty():
    assert _extract_json("") is None
    assert _extract_json("   ") is None


def test_extract_json_returns_none_for_plain_prose():
    assert _extract_json("No violations found in the diff.") is None


def test_extract_json_finds_last_object_when_multiple():
    # Prose might contain a JSON snippet early, then the real output later.
    text = '{"junk": true} some more text {"verdict": "approve", "summary": "final"}'
    result = _extract_json(text)
    # Should find the last `{` — the final object.
    assert result["verdict"] == "approve"


def test_extract_json_handles_nested_object():
    text = '{"verdict": "request_changes", "summary": "bad", "comments": [{"file": "a.py", "line": 1, "message": "x"}]}'
    result = _extract_json(text)
    assert result["comments"][0]["file"] == "a.py"


# ── _parse_and_validate ───────────────────────────────────────────────────────

def test_parse_and_validate_returns_typed_object_on_valid_json():
    valid = '{"verdict": "approve", "summary": "Looks good."}'
    result, error = _parse_and_validate(valid, ReviewerOutput)
    assert result is not None
    assert isinstance(result, ReviewerOutput)
    assert result.verdict == "approve"
    assert error == ""


def test_parse_and_validate_returns_error_on_no_json():
    result, error = _parse_and_validate("not json", ReviewerOutput)
    assert result is None
    assert "no JSON" in error


def test_parse_and_validate_returns_error_on_schema_mismatch():
    # Valid JSON but missing `verdict` (required field).
    result, error = _parse_and_validate('{"summary": "ok"}', ReviewerOutput)
    assert result is None
    assert error != ""


def test_parse_and_validate_returns_error_on_wrong_verdict_value():
    # `verdict` must be one of the Literal values.
    result, error = _parse_and_validate('{"verdict": "maybe", "summary": "ok"}', ReviewerOutput)
    assert result is None
    assert error != ""


def test_parse_and_validate_accepts_full_output():
    full = """{
        "verdict": "request_changes",
        "summary": "Found a policy violation.",
        "comments": [{"file": "app.py", "line": 10, "message": "issue here"}],
        "blocking_questions": []
    }"""
    result, error = _parse_and_validate(full, ReviewerOutput)
    assert result is not None
    assert result.verdict == "request_changes"
    assert len(result.comments) == 1


# ── _retry_message ────────────────────────────────────────────────────────────

def test_retry_message_contains_error():
    msg = _retry_message("missing field: verdict")
    assert "missing field: verdict" in msg


def test_retry_message_instructs_json_output():
    msg = _retry_message("some error")
    assert "JSON" in msg


def test_retry_message_snapshot():
    """Snapshot: retry message format must not change silently."""
    msg = _retry_message("1 validation error for ReviewerOutput\nverdict\n  Field required")
    # If this assertion fails after an intentional change, update it deliberately.
    assert msg.startswith("Your previous output was invalid:")
    assert "Emit valid JSON" in msg


# D1: a tool-calling role (coder, reviewer, test_writer) never emits text — the
# retry correction must tell it to call the tool again, not to emit JSON prose.

def test_retry_message_for_tool_call_role_names_the_tool():
    msg = _retry_message("summary — Field required", tool_name="submit_coder_report")
    assert "submit_coder_report" in msg
    assert "summary — Field required" in msg


def test_retry_message_for_tool_call_role_does_not_mention_markdown_fences():
    msg = _retry_message("summary — Field required", tool_name="submit_coder_report")
    assert "markdown fences" not in msg
    assert "JSON" not in msg


def test_retry_message_for_text_role_is_unchanged():
    """No tool_name → falls back to the existing text-path wording verbatim."""
    msg = _retry_message("some error")
    assert "Emit valid JSON matching the schema exactly — no prose, no markdown fences." in msg


# ── _read_output ──────────────────────────────────────────────────────────────
# D2: the failing payload must survive validation failure — otherwise the only
# record left of a bad run is a Pydantic error string with no evidence behind it.

def test_read_output_error_names_field_and_preserves_payload(tmp_path):
    output_path = tmp_path / "coder.json"
    # Pydantic's own error repr only shows the *offending field's* value for a
    # literal mismatch — not sibling fields. The sensor must attach the whole
    # payload, or `files_changed` here is lost evidence.
    payload = {"status": "bogus", "summary": "ok", "files_changed": ["src/Foo.cs"]}
    output_path.write_text(json.dumps(payload))

    result, category, error = _read_output(output_path, CoderOutput, [])

    assert result is None
    assert category is None  # schema validation failure has no #76 evidence
    assert "status" in error
    assert "src/Foo.cs" in error  # the offending payload itself, not just the field name


def test_read_output_truncates_oversized_payload(tmp_path):
    output_path = tmp_path / "coder.json"
    payload = {"status": "bogus", "summary": "ok", "files_changed": ["x" * 10_000]}
    output_path.write_text(json.dumps(payload))

    _, _, error = _read_output(output_path, CoderOutput, [])

    assert len(error) < 5_000


def test_read_output_missing_file_lists_output_directory(tmp_path):
    output_dir = tmp_path / ".pi-output"
    output_dir.mkdir()
    (output_dir / "other.json").write_text("{}")
    output_path = output_dir / "coder.json"

    _, category, error = _read_output(output_path, CoderOutput, [])

    assert category == "unknown"  # no provider_errors, no tool_validation_errors
    assert "other.json" in error


def test_read_output_missing_file_names_tool_validation_rejection(tmp_path):
    """When PI's AJV layer rejected the tool call (#68), the extension never
    ran and the output file was never written — but the cause is known, not
    just its symptom. The error must name the tool and the rejected field,
    not just report an empty directory."""
    output_path = tmp_path / ".pi-output" / "coder.json"
    tool_validation_errors = [
        'submit_coder_report: Validation failed for tool "submit_coder_report":\n'
        "  - summary: must have required property 'summary'\n\n"
        'Received arguments:\n{"status": "done", "files_changed": ["src/BooksController.cs"]}'
    ]

    _, category, error = _read_output(output_path, CoderOutput, tool_validation_errors)

    assert category == "agent-capability"
    assert "submit_coder_report" in error
    assert "summary" in error
    assert "rejected the tool call before the extension ran" in error


def test_read_output_missing_file_without_validation_error_states_both_possibilities(tmp_path):
    """When PI reported no tool_execution_end rejection, we cannot tell whether
    the extension never ran or ran and failed silently — asserting either
    cause would be a fabricated diagnosis, so both must be named."""
    output_path = tmp_path / ".pi-output" / "coder.json"

    _, category, error = _read_output(output_path, CoderOutput, [])

    assert category == "unknown"
    assert "never invoked" in error
    assert "ran and failed" in error


def test_read_output_missing_file_names_provider_failure(tmp_path):
    """A provider call that never succeeded explains the missing file outright.

    In the 2026-08-10 04:05 outage the endpoint was unreachable, so the model
    was never reached and no tool was ever called. Reporting "cause unknown"
    there sent the investigation after the extension for hours. When PI says
    the provider call failed, that IS the cause and must be named."""
    output_path = tmp_path / ".pi-output" / "coder.json"

    _, category, error = _read_output(
        output_path, CoderOutput, [],
        provider_errors=["after 3 attempts: Connection error."],
    )

    assert category == "infra"
    assert "Connection error." in error
    assert "cause unknown" not in error


def test_read_output_provider_failure_outranks_tool_validation(tmp_path):
    """A model that was never reached cannot have produced a bad tool call, so
    the provider failure is the primary cause, not a co-equal footnote."""
    output_path = tmp_path / ".pi-output" / "coder.json"

    _, category, error = _read_output(
        output_path, CoderOutput, ["submit_coder_report: rejected"],
        provider_errors=["after 3 attempts: Connection error."],
    )

    assert category == "infra"  # provider failure outranks tool validation, same as the message
    assert "Connection error." in error


# ── RoleOutputInvalid ─────────────────────────────────────────────────────────

def test_role_output_invalid_has_structured_attrs():
    exc = RoleOutputInvalid("reviewer", 2, "no JSON found")
    assert exc.role_name == "reviewer"
    assert exc.attempts == 2
    assert exc.last_error == "no JSON found"
    assert exc.category is None
    assert "reviewer" in str(exc)
    assert "2" in str(exc)


def test_role_output_invalid_carries_category_when_provided():
    exc = RoleOutputInvalid("coder", 2, "extension output file not written", category="infra")
    assert exc.category == "infra"


# ── run_role_with_schema — attribution + per-node token summary ───────────────
#
# Incident: a run makes up to two PI sub-calls per role (max_retries: 1 → 2
# attempts) and the subprocess log line named neither role nor attempt, so
# tokens from one sub-attempt were mistaken for the whole node's cost. These
# tests mock run_pi so no PI subprocess/isolation is involved.

from pydantic import BaseModel


class _WidgetOutput(BaseModel):
    value: str


def _minimal_role_cfg(max_retries: int = 1) -> dict:
    # No unix_user / output_file / pi_extension — exercises the plain
    # text-parsing path with no sandbox/isolation side effects.
    return {"recipe": "widget.yaml", "max_retries": max_retries}


def _pi_result(text: str, tokens: int, turns: int = 0):
    from factory.agents.backends.pi import PIResult
    result = PIResult(text=text, tokens=tokens, status="completed", returncode=0, raw_stderr="")
    result.turns = turns
    return result


def test_run_role_with_schema_labels_pi_call_with_role_and_attempt(monkeypatch):
    """The label passed to run_pi must self-attribute: which role, which attempt."""
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    from factory.role_runner import run_role_with_schema

    with (
        patch("factory.role_runner._load_role_config", return_value=_minimal_role_cfg()),
        patch("factory.role_runner.run_pi", return_value=_pi_result('{"value": "ok"}', 10)) as mock_run_pi,
    ):
        run_role_with_schema("widget", {}, _WidgetOutput, workspace="/ws", env={})

    _, kwargs = mock_run_pi.call_args
    assert kwargs["log_label"] == "widget attempt 1/2"


def test_run_role_with_schema_logs_summed_tokens_on_success(monkeypatch, caplog):
    """After sub-attempts finish, one line reports role, sub-attempt count, and summed tokens."""
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    from factory.role_runner import run_role_with_schema

    results = [_pi_result("not json", 5), _pi_result('{"value": "ok"}', 7)]
    with (
        patch("factory.role_runner._load_role_config", return_value=_minimal_role_cfg()),
        patch("factory.role_runner.run_pi", side_effect=results),
        caplog.at_level("INFO", logger="factory.role_runner"),
    ):
        run_role_with_schema("widget", {}, _WidgetOutput, workspace="/ws", env={})

    [summary] = [r for r in caplog.records if "sub_attempts" in r.message]
    assert "widget" in summary.message
    assert "sub_attempts=2" in summary.message
    assert "total_tokens=12" in summary.message


def test_run_role_with_schema_logs_summed_tokens_before_raising_on_exhaustion(monkeypatch, caplog):
    """Escalation path (RoleOutputInvalid) must still emit the token summary — the
    tokens were spent whether or not the role ultimately produced valid output."""
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    from factory.role_runner import run_role_with_schema

    results = [_pi_result("not json", 5), _pi_result("still not json", 6)]
    with (
        patch("factory.role_runner._load_role_config", return_value=_minimal_role_cfg()),
        patch("factory.role_runner.run_pi", side_effect=results),
        caplog.at_level("INFO", logger="factory.role_runner"),
    ):
        with pytest.raises(RoleOutputInvalid):
            run_role_with_schema("widget", {}, _WidgetOutput, workspace="/ws", env={})

    [summary] = [r for r in caplog.records if "sub_attempts" in r.message]
    assert "sub_attempts=2" in summary.message
    assert "total_tokens=11" in summary.message


def test_run_role_with_schema_logs_turns_and_tokens_per_turn(monkeypatch, caplog):
    """Fix #33: the completion line must carry summed turns and the derived
    tokens-per-turn — the number that tells many-cheap-turns (repetition
    loop) apart from few-expensive-turns (context accumulation) without the
    reader dividing tokens/turns by hand."""
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    from factory.role_runner import run_role_with_schema

    results = [_pi_result("not json", 5, turns=2), _pi_result('{"value": "ok"}', 7, turns=3)]
    with (
        patch("factory.role_runner._load_role_config", return_value=_minimal_role_cfg()),
        patch("factory.role_runner.run_pi", side_effect=results),
        caplog.at_level("INFO", logger="factory.role_runner"),
    ):
        run_role_with_schema("widget", {}, _WidgetOutput, workspace="/ws", env={})

    [summary] = [r for r in caplog.records if "sub_attempts" in r.message]
    assert "total_turns=5" in summary.message
    assert "tokens_per_turn=2.4" in summary.message


# ── run_role_with_schema — verdict recovery after PIProcessExitedEarly (#119) ──
#
# The role's terminal submit tool (test_writer.ts/coder.ts/reviewer.ts) writes
# output_file synchronously inside execute(), before ctx.shutdown()/abort ever
# run. When pi's process is later SIGKILLed by the stdin-close grace period
# (task #82/#119 — the docker-exec-wrapped `pi` sometimes never exits on its
# own even after a verdict was produced), _execute_pi raises
# PIProcessExitedEarly and the verdict already on disk was being discarded,
# turning a real agent verdict (e.g. test_writer's `blocked`) into an opaque
# infra failure and bypassing #116's test_writer -> escalate edge.

def _role_cfg_with_output_file(max_retries: int = 1) -> dict:
    return {
        "recipe": "widget.yaml", "max_retries": max_retries,
        "output_file": "widget.json", "submit_tool": "submit_widget_report",
    }


def _process_exited_early(label: str = "widget attempt 1/2"):
    from factory.agents.backends.pi import PIProcessExitedEarly, ProcessExitOutcome
    outcome = ProcessExitOutcome(returncode=-9, stderr_tail="")
    return PIProcessExitedEarly(log_label=label, outcome=outcome)


def test_run_role_with_schema_recovers_verdict_written_before_kill(monkeypatch, tmp_path, caplog):
    """A verdict written to output_file before pi was killed must still be
    returned — the kill is a lifecycle straggler, not evidence the agent's
    submitted output is untrustworthy."""
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    from factory.role_runner import run_role_with_schema

    workspace = tmp_path / "ws"
    workspace.mkdir()

    def _write_verdict_then_get_killed(*_args, **_kwargs):
        # Mirrors the real sequence: the extension writes output_file DURING
        # the (mocked-away) pi subprocess run, then the process is killed
        # before run_pi returns — output_path.unlink()'s pre-attempt cleanup
        # (real code, run before this mock is invoked) has already happened
        # by the time this fires, so writing here is the only faithful way
        # to simulate "verdict landed on disk mid-run."
        (workspace / "widget.json").write_text(json.dumps({"value": "blocked"}))
        raise _process_exited_early()

    with (
        patch("factory.role_runner._load_role_config", return_value=_role_cfg_with_output_file()),
        patch("factory.role_runner.run_pi", side_effect=_write_verdict_then_get_killed),
        caplog.at_level("WARNING", logger="factory.role_runner"),
    ):
        result = run_role_with_schema(
            "widget", {}, _WidgetOutput, workspace=str(workspace), env={},
        )

    assert result.value == "blocked"
    assert not (workspace / "widget.json").exists()  # _cleanup_output ran
    [warning] = [r for r in caplog.records if "already written to disk" in r.message]
    assert "widget" in warning.message


def test_run_role_with_schema_reraises_process_exited_early_when_no_output_file(monkeypatch, tmp_path):
    """No output file on disk means there is no verdict to recover — the kill
    must surface as the infra failure it is, not be silently swallowed."""
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    from factory.agents.backends.pi import PIProcessExitedEarly
    from factory.role_runner import run_role_with_schema

    workspace = tmp_path / "ws"
    workspace.mkdir()

    with (
        patch("factory.role_runner._load_role_config", return_value=_role_cfg_with_output_file()),
        patch("factory.role_runner.run_pi", side_effect=_process_exited_early()),
    ):
        with pytest.raises(PIProcessExitedEarly):
            run_role_with_schema("widget", {}, _WidgetOutput, workspace=str(workspace), env={})


def test_run_role_with_schema_reraises_process_exited_early_when_output_file_is_corrupt(monkeypatch, tmp_path):
    """A file that exists but fails schema validation is NOT trusted as a
    recovered verdict — a kill mid-write can leave a partial/corrupt file,
    and that must fall through to the ordinary failure path, not a silent
    (and possibly wrong) success."""
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    from factory.agents.backends.pi import PIProcessExitedEarly
    from factory.role_runner import run_role_with_schema

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "widget.json").write_text('{"value": ')  # truncated mid-write

    with (
        patch("factory.role_runner._load_role_config", return_value=_role_cfg_with_output_file()),
        patch("factory.role_runner.run_pi", side_effect=_process_exited_early()),
    ):
        with pytest.raises(PIProcessExitedEarly):
            run_role_with_schema("widget", {}, _WidgetOutput, workspace=str(workspace), env={})


# ── missing-output evidence ───────────────────────────────────────────────────
# The UNKNOWN branch of _missing_output_error refuses to name a cause because it
# has none. These pin the evidence that lets a human name it — the model's own
# words, which were accumulated into PIResult.text and then discarded here.


def test_missing_output_echoes_what_the_model_said_instead(tmp_path):
    prose = "I have reviewed the repository and here is my summary of changes."
    _result, category, error = _read_output(
        tmp_path / "coder.json", CoderOutput, [], [], prose
    )
    assert category == "unknown"
    assert prose in error


def test_missing_output_distinguishes_silence_from_prose(tmp_path):
    _result, _category, error = _read_output(
        tmp_path / "coder.json", CoderOutput, [], [], ""
    )
    assert "model produced no assistant text" in error


def test_missing_output_keeps_both_ends_of_a_long_answer(tmp_path):
    # Opening sentences carry a refusal or misread task; a report emitted as
    # text rather than as a tool call lands at the very end. Truncating to the
    # head alone would lose exactly the second case.
    head, tail = "OPENING_MARKER", '{"status": "done"}'
    prose = head + ("x" * 8000) + tail
    _result, _category, error = _read_output(
        tmp_path / "coder.json", CoderOutput, [], [], prose
    )
    assert head in error
    assert tail in error
    assert "chars elided" in error


def test_provider_failure_still_wins_over_model_text(tmp_path):
    # A model that was never reached explains the missing file entirely; its
    # text (if any) must not displace that named cause.
    _result, category, error = _read_output(
        tmp_path / "coder.json", CoderOutput, [], ["Connection error."], "partial"
    )
    assert category == "infra"
    assert "the model was never reached" in error


# ── provider-down vs bad-output + output-first classification ─────────────────

def test_valid_output_is_accepted_even_on_nonzero_exit(monkeypatch):
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    from factory.agents.backends.pi import PIResult
    from factory.role_runner import run_role_with_schema

    # Process killed on exit (rc=-9) after writing valid output — must succeed!
    killed_result = PIResult(text='{"value": "ok"}', tokens=10, status="completed", returncode=-9, raw_stderr="killed")
    with (
        patch("factory.role_runner._load_role_config", return_value=_minimal_role_cfg(max_retries=0)),
        patch("factory.role_runner.run_pi", return_value=killed_result),
    ):
        out = run_role_with_schema("widget", {}, _WidgetOutput, workspace="/ws", env={})
    assert out.value == "ok"


def test_provider_down_retries_without_consuming_content_budget_and_raises(monkeypatch):
    monkeypatch.setenv("FACTORY_ISOLATION", "none")
    from factory.agents.backends.pi import PIResult
    from factory import role_provider_retry, role_runner

    down_result = PIResult(text="", tokens=0, status="error", returncode=1, raw_stderr="connection refused")
    monkeypatch.setattr(role_provider_retry, "_PROVIDER_RETRY_ATTEMPTS", 2)
    monkeypatch.setattr(role_provider_retry.time, "sleep", lambda _s: None)

    with (
        patch("factory.role_runner._load_role_config", return_value=_minimal_role_cfg(max_retries=1)),
        patch("factory.role_runner.run_pi", return_value=down_result),
    ):
        with pytest.raises(role_runner.AgentExecutionError) as exc_info:
            role_runner.run_role_with_schema("widget", {}, _WidgetOutput, workspace="/ws", env={})

    assert exc_info.value.attempts == 2
    assert exc_info.value.category == "infra"
    assert "connection refused" in exc_info.value.last_error


def test_pi_tools_flag_is_the_declared_tool_list():
    from factory.role_runner import _pi_flags_and_env

    flags, _ = _pi_flags_and_env({"pi_tools": ["read", "grep", "find", "ls"]}, "/ws")

    assert flags == ["--tools", "read,grep,find,ls"]


def test_whole_workspace_readonly_pi_role_without_a_tool_list_gets_no_writing_tools():
    from factory.role_runner import _pi_flags_and_env

    flags, _ = _pi_flags_and_env({"readonly": ["."]}, "/ws")

    assert flags == ["--tools", "read,grep,find,ls"]


def test_whole_workspace_readonly_drops_writing_tools_from_a_declared_list():
    from factory.role_runner import _pi_flags_and_env

    flags, _ = _pi_flags_and_env({"readonly": True, "pi_tools": ["read", "bash", "edit"]}, "/ws")

    assert flags == ["--tools", "read"]


def test_everything_but_test_files_is_not_a_whole_workspace_lock():
    from factory.role_pi_flags import _pi_flags_and_env

    flags, _ = _pi_flags_and_env({"readonly": ["@all-but-test-files"], "pi_tools": ["read", "edit"]}, "/ws")
    assert "edit" in flags[flags.index("--tools") + 1]


def test_folder_readonly_leaves_the_tool_list_alone_because_locked_paths_enforces_it():
    from factory.role_runner import _pi_flags_and_env

    flags, _ = _pi_flags_and_env({"readonly": ["tests/"], "pi_tools": ["read", "bash"]}, "/ws")

    assert flags == ["--tools", "read,bash"]


_ADAPTER = "/sbx/npm/mcp-adapter/index.ts"


def test_mcp_node_with_a_role_extension_loads_the_adapter_explicitly_and_allows_its_tool():
    from factory.role_runner import _pi_flags_and_env

    cfg = {"pi_extension": "extensions/submit.ts", "pi_tools": ["read"], "pi_mcp_adapter": _ADAPTER}
    flags, _ = _pi_flags_and_env(cfg, "/ws")

    assert flags[flags.index("-e", flags.index("--no-extensions") + 2) + 1] == _ADAPTER
    assert flags[flags.index("--tools") + 1] == "read,mcp"


def test_mcp_node_without_a_role_extension_still_allows_the_adapter_tool_but_is_not_loaded_twice():
    from factory.role_runner import _pi_flags_and_env

    flags, _ = _pi_flags_and_env({"pi_tools": ["read"], "pi_mcp_adapter": _ADAPTER}, "/ws")

    assert "-e" not in flags and flags == ["--tools", "read,mcp"]


def test_node_without_mcp_servers_gets_no_adapter_flags():
    from factory.role_runner import _pi_flags_and_env

    flags, _ = _pi_flags_and_env({"pi_extension": "extensions/submit.ts", "pi_tools": ["read"]}, "/ws")

    assert _ADAPTER not in flags and flags[flags.index("--tools") + 1] == "read"
