"""Unit tests for PIBackend — subprocess stubbed, no real PI process needed."""

from __future__ import annotations

import json
import textwrap
from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from factory.agents.backends.pi import PiConfigFiles
from factory.agents.backends.pi import (
    PIResult,
    PIBackend,
    _render_recipe,
    _detect_provider,
    _model_command,
    _parse_stdout_event,
    _accumulate_state,
    _build_pi_result,
    _build_rpc_commands,
    _resolve_context_window,
    _models_json,
    _FORWARDED_KEYS,
)
from factory.output_adapters import make_pi_output_callback as _make_pi_output_callback


# ── Recipe rendering ──────────────────────────────────────────────────────────

def test_render_recipe_returns_system_and_task(tmp_path):
    recipe = tmp_path / "test.yaml"
    recipe.write_text(textwrap.dedent("""\
        instructions: "You are a coder for {{ repo }}."
        prompt: "Fix the bug in {{ workspace }}."
    """))
    with patch("factory.agents.backends.pi._HOST_RECIPES_DIR", str(tmp_path)):
        system, task = _render_recipe("test.yaml", {"repo": "org/api", "workspace": "/tmp/ws"})
    assert system == "You are a coder for org/api."
    assert task == "Fix the bug in /tmp/ws."


def test_render_recipe_missing_keys_renders_empty(tmp_path):
    recipe = tmp_path / "empty.yaml"
    recipe.write_text("{}")
    with patch("factory.agents.backends.pi._HOST_RECIPES_DIR", str(tmp_path)):
        system, task = _render_recipe("empty.yaml", {})
    assert system == ""
    assert task == ""


# ── Provider detection ────────────────────────────────────────────────────────

@pytest.mark.parametrize("env,expected", [
    ({"OPENAI_API_KEY": "sk-1"}, None),  # an ambient key never picks a provider
    ({"GEMINI_API_KEY": "key"}, None),
    ({"PI_BASE_URL": "http://llama.lan:8081/v1"}, "custom"),
    ({}, None),
])
def test_detect_provider(env, expected):
    assert _detect_provider(env) == expected


def test_model_command_with_pi_provider():
    cmd = _model_command({"PI_PROVIDER": "compat_chat", "PI_MODEL": "model-x"})
    assert cmd == {"type": "set_model", "provider": "compat_chat", "modelId": "model-x"}


def test_model_command_returns_none_when_no_provider():
    assert _model_command({}) is None


# ── RPC command building ──────────────────────────────────────────────────────

def test_build_rpc_commands_includes_set_model_and_prompt():
    cmds = _build_rpc_commands("do the thing", {"PI_PROVIDER": "compat_chat"})
    assert cmds[0]["type"] == "set_model"
    assert cmds[-1] == {"type": "prompt", "message": "do the thing"}


def test_build_rpc_commands_omits_set_model_when_no_provider():
    cmds = _build_rpc_commands("task", {})
    assert len(cmds) == 1
    assert cmds[0]["type"] == "prompt"


# ── Context window resolution ─────────────────────────────────────────────────
#
# PI's model registry falls back to a hardcoded 128000 whenever contextWindow
# is absent from models.json, silently understating the real window and
# triggering compaction ~150K tokens early. The provider's env is the
# established seam for config data (same path as OPENAI_HOST/PI_MODEL), so
# the real value must flow through PI_CONTEXT_WINDOW rather than a literal.

def test_resolve_context_window_parses_valid_int():
    assert _resolve_context_window({"PI_CONTEXT_WINDOW": "262144"}, "qwen3.6-35b") == 262144


def test_resolve_context_window_raises_on_non_integer():
    with pytest.raises(ValueError, match="not-a-number"):
        _resolve_context_window({"PI_CONTEXT_WINDOW": "not-a-number"}, "qwen3.6-35b")


@pytest.mark.parametrize("bad_value", ["0", "-1"])
def test_resolve_context_window_raises_on_non_positive(bad_value):
    with pytest.raises(ValueError, match=bad_value):
        _resolve_context_window({"PI_CONTEXT_WINDOW": bad_value}, "qwen3.6-35b")


def test_resolve_context_window_returns_none_when_absent(caplog):
    with caplog.at_level("WARNING"):
        result = _resolve_context_window({}, "qwen3.6-35b")
    assert result is None
    assert "qwen3.6-35b" in caplog.text
    assert "128000" in caplog.text


def test_models_json_declares_context_window_when_provided():
    payload = json.loads(_models_json("http://host/v1", "key", "qwen3.6-35b", context_window=262144))
    assert payload["providers"]["custom"]["models"][0]["contextWindow"] == 262144


def test_models_json_omits_context_window_when_none():
    payload = json.loads(_models_json("http://host/v1", "key", "qwen3.6-35b", context_window=None))
    assert "contextWindow" not in payload["providers"]["custom"]["models"][0]


def test_models_json_defaults_supports_usage_in_streaming_to_false(monkeypatch):
    # Default stays False: some local hosts reject the stream_options param
    # this flag adds (see git history on _models_json's compat block).
    monkeypatch.delenv("PI_SUPPORTS_USAGE_IN_STREAMING", raising=False)
    payload = json.loads(_models_json("http://host/v1", "key", "qwen3.6-35b"))
    assert payload["providers"]["custom"]["compat"]["supportsUsageInStreaming"] is False


def test_models_json_honors_supports_usage_in_streaming_opt_in(monkeypatch):
    # Tracker #123 live experiment: flip via env, no code change per attempt.
    monkeypatch.setenv("PI_SUPPORTS_USAGE_IN_STREAMING", "1")
    payload = json.loads(_models_json("http://host/v1", "key", "qwen3.6-35b"))
    assert payload["providers"]["custom"]["compat"]["supportsUsageInStreaming"] is True


def test_pi_context_window_is_forwarded_to_sandbox_container():
    # Without this, the value is computed on the host but never reaches PI
    # running inside the container — same class of bug as an unforwarded
    # OPENAI_HOST.
    assert "PI_CONTEXT_WINDOW" in _FORWARDED_KEYS


# ── Event parsing ─────────────────────────────────────────────────────────────

def test_parse_stdout_event_valid_json():
    line = json.dumps({"type": "message_update", "text": "hello"})
    event = _parse_stdout_event(line + "\n", None)
    assert event == {"type": "message_update", "text": "hello"}


def test_parse_stdout_event_blank_line():
    assert _parse_stdout_event("   \n", None) is None


def test_parse_stdout_event_non_json_fires_raw_callback():
    received = []
    cb = lambda e: received.append(e)
    result = _parse_stdout_event("not json\n", cb)
    assert result is None
    assert received[0]["type"] == "_raw"


# ── State accumulation ────────────────────────────────────────────────────────

def test_accumulate_message_update_appends_text():
    state = {"text_chunks": [], "tokens": 0, "status": "unknown"}
    event = {"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "hello"}}
    _accumulate_state(event, "message_update", state)
    assert state["text_chunks"] == ["hello"]


def test_accumulate_message_update_uses_delta_field():
    state = {"text_chunks": [], "tokens": 0, "status": "unknown"}
    event = {"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "world"}}
    _accumulate_state(event, "message_update", state)
    assert state["text_chunks"] == ["world"]


def test_accumulate_agent_end_sets_completed():
    state = {"text_chunks": [], "tokens": 0, "status": "unknown"}
    _accumulate_state({"type": "agent_end"}, "agent_end", state)
    assert state["status"] == "completed"


def test_accumulate_turn_end_adds_tokens():
    state = {"text_chunks": [], "tokens": 10, "status": "unknown"}
    _accumulate_state(
        {"type": "turn_end", "message": {"usage": {"input": 5, "output": 3}}},
        "turn_end", state,
    )
    assert state["tokens"] == 18


def test_accumulate_error_sets_status_and_appends_message():
    state = {"text_chunks": [], "tokens": 0, "status": "unknown"}
    _accumulate_state({"type": "error", "message": "context limit exceeded"}, "error", state)
    assert state["status"] == "error"
    assert any("context limit exceeded" in chunk for chunk in state["text_chunks"])


# ── Provider-call failures (outage 2026-08-10 04:05) ──────────────────────────
#
# PI narrates a failing provider call ONLY through auto_retry_* events. When the
# configured base_url was unreachable, PI retried three times, emitted
# finalError="Connection error.", then ended the turn normally with zero tokens.
# Nothing read those events, so the worker logged "outcome=failed, tokens=0" and
# the real cause — the endpoint — was invisible. These assert the events are
# captured so the failure names itself.

def test_accumulate_auto_retry_end_records_final_provider_error():
    state = {"text_chunks": [], "tokens": 0, "status": "unknown"}
    _accumulate_state(
        {"type": "auto_retry_end", "success": False, "attempt": 3,
         "finalError": "Connection error."},
        "auto_retry_end", state,
    )
    assert state["provider_errors"] == ["after 3 attempts: Connection error."]


def test_accumulate_auto_retry_end_ignores_recovered_retry():
    """A retry that eventually succeeded is not a failure worth reporting."""
    state = {"text_chunks": [], "tokens": 0, "status": "unknown"}
    _accumulate_state(
        {"type": "auto_retry_end", "success": True, "attempt": 2},
        "auto_retry_end", state,
    )
    assert state.get("provider_errors", []) == []


def test_pi_result_carries_provider_errors():
    state = {
        "text_chunks": [], "tokens": 0, "status": "completed",
        "provider_errors": ["after 3 attempts: Connection error."],
    }
    result = _build_pi_result(state, [], SimpleNamespace(returncode=0), False, False)
    assert result.provider_errors == ["after 3 attempts: Connection error."]


# ── Zero-token terminal turn (tracker #77 / #68) ────────────────────────────
#
# A served response that consumed zero tokens is structurally impossible for
# real model work — every provider bills at least the input tokens for a
# completion. Tracker #68 saw this surface as "cause unknown": turns=1,
# tokens=0, a terminal agent_end, and every layer above reported success on
# the 200. A zero-token completed run must carry a NAMED outcome, not read as
# an ordinary (if empty) success.

def test_build_pi_result_names_zero_token_completion():
    state = {"text_chunks": [], "tokens": 0, "status": "completed", "turns": 1}
    result = _build_pi_result(state, [], SimpleNamespace(returncode=0), False, False)
    assert result.zero_token_outcome is not None
    assert result.zero_token_outcome.turns == 1


def test_build_pi_result_no_zero_token_outcome_when_tokens_present():
    state = {"text_chunks": [], "tokens": 100, "status": "completed", "turns": 3}
    result = _build_pi_result(state, [], SimpleNamespace(returncode=0), False, False)
    assert result.zero_token_outcome is None


def test_build_pi_result_no_zero_token_outcome_for_non_completed_status():
    """Zero tokens is expected (not anomalous) for a run that never reached a
    terminal agent_end — e.g. PIProcessExitedEarly already names that case."""
    state = {"text_chunks": [], "tokens": 0, "status": "process_exited", "turns": 0}
    result = _build_pi_result(state, [], SimpleNamespace(returncode=1), False, False)
    assert result.zero_token_outcome is None


def test_execute_pi_raises_pi_produced_no_tokens_on_zero_token_completion(caplog):
    """A completed run with zero tokens must raise a distinct, named error —
    not return a truncated PIResult that reads as success."""
    from factory.agents.backends.pi import PIProducedNoTokens

    result = _stub_run_pi(tokens=0, status="completed", returncode=0)
    result.turns = 1
    result.zero_token_outcome = _zero_token_outcome(turns=1)
    with (
        patch("factory.agents.backends.pi._render_recipe", return_value=("sys", "task")),
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi._build_invocation", return_value=(["pi"], "/ws", {})),
        patch("factory.agents.backends.pi._run_subprocess", return_value=result),
        caplog.at_level("INFO", logger="factory.agents.backends.pi"),
    ):
        from factory.agents.backends.pi import run_pi_direct
        with pytest.raises(PIProducedNoTokens) as exc_info:
            run_pi_direct(system_prompt="sys", task_prompt="task", workspace="/ws")

    assert "zero tokens" in str(exc_info.value).lower()
    [record] = [r for r in caplog.records if "PI subprocess" in r.message]
    assert "turns=1" in record.message


def _zero_token_outcome(*, turns: int):
    from factory.agents.backends.pi import ZeroTokenOutcome
    return ZeroTokenOutcome(turns=turns)


# ── PIResult.succeeded ────────────────────────────────────────────────────────

def test_pi_result_succeeded_requires_zero_exit_and_completed_status():
    assert PIResult(text="", tokens=0, status="completed", returncode=0, raw_stderr="").succeeded
    assert not PIResult(text="", tokens=0, status="unknown", returncode=0, raw_stderr="").succeeded
    assert not PIResult(text="", tokens=0, status="completed", returncode=1, raw_stderr="").succeeded


# ── OutputBuffer callback ─────────────────────────────────────────────────────

def _make_mock_buffer():
    buf = MagicMock()
    buf.calls = []
    buf.write = lambda text, stream: buf.calls.append((text, stream))
    return buf


def test_pi_callback_message_update_streams_to_stdout():
    buf = _make_mock_buffer()
    chunks: list[str] = []
    cb = _make_pi_output_callback(buf, chunks)
    cb({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "hello"}})
    assert chunks == ["hello"]
    cb({"type": "agent_end"})
    assert ("hello\n", "stdout") in buf.calls


def test_pi_callback_tool_execution_start_writes_summary():
    buf = _make_mock_buffer()
    cb = _make_pi_output_callback(buf, [])
    cb({"type": "tool_execution_start", "toolName": "bash", "args": {"command": "ls"}})
    assert any("bash" in text and "ls" in text for text, _ in buf.calls)


def test_pi_callback_tool_execution_end_truncates_long_output():
    buf = _make_mock_buffer()
    cb = _make_pi_output_callback(buf, [])
    cb({"type": "tool_execution_end", "result": "x" * 3000})
    written = "".join(t for t, _ in buf.calls)
    assert "…" in written


def test_pi_callback_raw_stderr_writes_to_stderr():
    buf = _make_mock_buffer()
    cb = _make_pi_output_callback(buf, [])
    cb({"type": "_raw", "text": "some error\n", "stream": "stderr"})
    assert ("some error\n", "stderr") in buf.calls


def test_pi_callback_error_event_writes_to_stderr():
    buf = _make_mock_buffer()
    cb = _make_pi_output_callback(buf, [])
    cb({"type": "error", "message": "context limit exceeded"})
    assert any("context limit exceeded" in text and stream == "stderr" for text, stream in buf.calls)


def test_pi_callback_thinking_update_writes_to_thinking_stream():
    buf = _make_mock_buffer()
    cb = _make_pi_output_callback(buf, [])
    # Thinking deltas arrive as message_update events with inner thinking_delta type.
    cb({"type": "message_update", "assistantMessageEvent": {"type": "thinking_delta", "delta": "let me reason...\n"}})
    assert any(stream == "thinking" for _, stream in buf.calls)


# ── PIBackend.run (subprocess stubbed) ────────────────────────────────────────

def _stub_run_pi(text="done", tokens=100, status="completed", returncode=0):
    from factory.agents.backends.pi import PIResult
    return PIResult(text=text, tokens=tokens, status=status, returncode=returncode, raw_stderr="")


def test_pi_backend_run_maps_to_agent_result(tmp_path):
    recipe = tmp_path / "coder.yaml"
    recipe.write_text("instructions: sys\nprompt: task")

    with (
        patch("factory.agents.backends.pi._HOST_RECIPES_DIR", str(tmp_path)),
        patch("factory.agents.backends.pi._run_subprocess", return_value=_stub_run_pi()),
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi._build_invocation", return_value=(["pi", "--mode", "rpc"], "/ws", {})),
    ):
        backend = PIBackend()
        result = backend.run(
            "coder.yaml",
            params={"workspace": "/ws", "task": "add endpoint"},
            container_id=None,
            workspace="/ws",
            env={},
        )

    assert result.succeeded
    assert result.text == "done"
    assert result.tokens == 100
    assert result.status == "completed"


def test_pi_backend_run_propagates_failure():
    with (
        patch("factory.agents.backends.pi._render_recipe", return_value=("sys", "task")),
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi._build_invocation", return_value=(["pi"], "/ws", {})),
        patch("factory.agents.backends.pi._run_subprocess", return_value=_stub_run_pi(status="timeout", returncode=1)),
    ):
        result = PIBackend().run("coder.yaml", {}, container_id=None, workspace="/ws", env={})

    assert not result.succeeded
    assert result.status == "timeout"


# ── PI subprocess log line — attribution + honest outcome ─────────────────────
#
# Incident: the log line named neither the role nor the sub-attempt, so a run
# with two PI calls per node was unattributable after the fact. Separately,
# a killed process whose extension had already emitted agent_end logged
# status="completed" — indistinguishable from real success to a human or grep.

def test_execute_pi_log_line_carries_caller_supplied_label(caplog):
    """The log line must name the node/attempt the caller identifies, not a bare 'PI subprocess'."""
    with (
        patch("factory.agents.backends.pi._render_recipe", return_value=("sys", "task")),
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi._build_invocation", return_value=(["pi"], "/ws", {})),
        patch("factory.agents.backends.pi._run_subprocess", return_value=_stub_run_pi()),
        caplog.at_level("INFO", logger="factory.agents.backends.pi"),
    ):
        from factory.agents.backends.pi import run_pi_direct
        run_pi_direct(
            system_prompt="sys", task_prompt="task", workspace="/ws",
            log_label="coder attempt 1/2",
        )

    assert any("coder attempt 1/2" in r.message for r in caplog.records)


def test_execute_pi_log_line_reports_turns_and_tokens_per_turn(caplog):
    """The completion log must surface turns and the derived tokens-per-turn —
    the number that distinguishes a repetition/retry stall (many cheap turns)
    from context-accumulation blowup (few expensive turns) without the
    reader having to divide by hand (fix #33)."""
    result = _stub_run_pi(tokens=100)
    result.turns = 4
    with (
        patch("factory.agents.backends.pi._render_recipe", return_value=("sys", "task")),
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi._build_invocation", return_value=(["pi"], "/ws", {})),
        patch("factory.agents.backends.pi._run_subprocess", return_value=result),
        caplog.at_level("INFO", logger="factory.agents.backends.pi"),
    ):
        from factory.agents.backends.pi import run_pi_direct
        run_pi_direct(system_prompt="sys", task_prompt="task", workspace="/ws")

    [record] = [r for r in caplog.records if "PI subprocess" in r.message]
    assert "turns=4" in record.message
    assert "tokens_per_turn=25.0" in record.message


def test_execute_pi_log_line_reports_zero_tokens_per_turn_without_crashing_on_zero_turns(caplog):
    """A process that exits before any turn_end event (PIProcessExitedEarly)
    still has state["turns"] == 0 — the log line must report that plainly
    instead of dividing by zero (Silent Fallback would instead swallow this
    and log nothing, which is worse than an honest 0)."""
    result = _stub_run_pi(tokens=50, status="process_exited", returncode=1)
    result.turns = 0
    with (
        patch("factory.agents.backends.pi._render_recipe", return_value=("sys", "task")),
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi._build_invocation", return_value=(["pi"], "/ws", {})),
        patch("factory.agents.backends.pi._run_subprocess", return_value=result),
        caplog.at_level("INFO", logger="factory.agents.backends.pi"),
    ):
        from factory.agents.backends.pi import run_pi_direct
        run_pi_direct(system_prompt="sys", task_prompt="task", workspace="/ws")

    [record] = [r for r in caplog.records if "PI subprocess" in r.message]
    assert "turns=0" in record.message
    assert "tokens_per_turn=0.0" in record.message


def test_execute_pi_logs_turns_before_raising_on_process_exited_early(caplog):
    """A run that fails early (PIProcessExitedEarly) must still log turns —
    the exception fires after the completion log, not instead of it."""
    from factory.agents.backends.pi import PIProcessExitedEarly, ProcessExitOutcome

    result = _stub_run_pi(tokens=30, status="process_exited", returncode=137)
    result.turns = 2
    result.process_exit_outcome = ProcessExitOutcome(returncode=137, stderr_tail="")
    with (
        patch("factory.agents.backends.pi._render_recipe", return_value=("sys", "task")),
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi._build_invocation", return_value=(["pi"], "/ws", {})),
        patch("factory.agents.backends.pi._run_subprocess", return_value=result),
        caplog.at_level("INFO", logger="factory.agents.backends.pi"),
    ):
        from factory.agents.backends.pi import run_pi_direct
        with pytest.raises(PIProcessExitedEarly):
            run_pi_direct(system_prompt="sys", task_prompt="task", workspace="/ws")

    [record] = [r for r in caplog.records if "PI subprocess" in r.message]
    assert "turns=2" in record.message


def test_pi_backend_run_maps_turns_to_agent_result():
    """AgentResult must carry turns through the AgentBackend protocol so
    callers using get_backend() (e.g. test_writer nodes) get the same
    diagnostic signal as role_runner callers of run_pi directly."""
    result = _stub_run_pi(tokens=100)
    result.turns = 7
    with (
        patch("factory.agents.backends.pi._render_recipe", return_value=("sys", "task")),
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi._build_invocation", return_value=(["pi"], "/ws", {})),
        patch("factory.agents.backends.pi._run_subprocess", return_value=result),
    ):
        backend = PIBackend()
        agent_result = backend.run(
            "coder.yaml", params={"workspace": "/ws"}, container_id=None, workspace="/ws", env={},
        )

    assert agent_result.turns == 7


def test_execute_pi_log_line_reports_failed_outcome_when_killed_after_agent_end(caplog):
    """A SIGKILLed process whose extension already sent agent_end sets status="completed"
    (see _accumulate_state) even though returncode != 0. PIResult.succeeded correctly
    computes False for this case — the log line must say so instead of echoing status."""
    killed = _stub_run_pi(status="completed", tokens=0, returncode=-9)
    with (
        patch("factory.agents.backends.pi._render_recipe", return_value=("sys", "task")),
        patch("factory.agents.backends.pi._write_pi_config", return_value=PiConfigFiles()),
        patch("factory.agents.backends.pi._build_invocation", return_value=(["pi"], "/ws", {})),
        patch("factory.agents.backends.pi._run_subprocess", return_value=killed),
        caplog.at_level("INFO", logger="factory.agents.backends.pi"),
    ):
        from factory.agents.backends.pi import run_pi_direct
        run_pi_direct(system_prompt="sys", task_prompt="task", workspace="/ws")

    [record] = [r for r in caplog.records if "PI subprocess" in r.message]
    assert "outcome=failed" in record.message
    assert "status=completed" in record.message  # raw status preserved for diagnosis
    assert "exit=-9" in record.message


# ── _stdin_watchdog unblocks on state even when output_file is set ────────────

@pytest.mark.anyio
async def test_stdin_watchdog_unblocks_on_state_when_output_file_missing():
    """Watchdog must close stdin when PI completes even if extension never wrote the file.

    Before the fix, the watchdog only polled for the output file when one was
    configured — ignoring agent_end. If the extension errored or the LLM output
    was malformed, the watchdog hung for PI_TIMEOUT_SECONDS (30 min).
    """
    import anyio
    from factory.agents.backends.pi import _stdin_watchdog

    closed = False

    class _FakeStdinClosable:
        async def aclose(self):
            nonlocal closed
            closed = True

    state: dict = {"status": "unknown"}

    async with anyio.create_task_group() as tg:
        tg.start_soon(_stdin_watchdog, _FakeStdinClosable(), "/nonexistent/output.json", state)
        await anyio.sleep(0.1)
        state["status"] = "completed"

    assert closed


@pytest.mark.anyio
async def test_stdin_watchdog_unblocks_on_file_before_state(tmp_path):
    """Watchdog still unblocks on file existence (happy path)."""
    import anyio
    from factory.agents.backends.pi import _stdin_watchdog

    closed = False

    class _FakeStdinClosable:
        async def aclose(self):
            nonlocal closed
            closed = True

    output = tmp_path / "result.json"
    state: dict = {"status": "unknown"}

    async with anyio.create_task_group() as tg:
        tg.start_soon(_stdin_watchdog, _FakeStdinClosable(), str(output), state)
        await anyio.sleep(0.1)
        output.write_text("{}")

    assert closed
    assert state["status"] == "unknown"  # file appeared before state changed


# ── _stdin_watchdog post-close grace period + survivor logging (task #82) ─────

@pytest.mark.anyio
async def test_stdin_watchdog_grace_period_reads_named_constant_not_literal(monkeypatch):
    """The post-stdin-close grace period must come from PI_STDIN_CLOSE_GRACE_SECONDS,
    not a hardcoded literal — task #82's fix must be tunable without a code change.
    Patching the constant to a tiny value and observing the kill fire on that
    schedule (not after 5s) proves the code reads the named source.
    """
    import anyio
    import factory.agents.backends._pi_survivors as survivors_module
    from factory.agents.backends.pi import _stdin_watchdog

    monkeypatch.setattr(survivors_module, "PI_STDIN_CLOSE_GRACE_SECONDS", 0.05)

    class _FakeStdinClosable:
        async def aclose(self):
            pass

    class _FakeProc:
        pid = 4242
        returncode = None

    state: dict = {"status": "completed"}
    killed_pids: list[int] = []

    def _fake_kill(pid):
        killed_pids.append(pid)

    with (
        patch("factory.agents.backends._pi_stdin._log_surviving_children"),
        patch("factory.agents.backends._pi_stdin._kill_proc_tree", _fake_kill),
    ):
        start = anyio.current_time()
        async with anyio.create_task_group() as tg:
            tg.start_soon(_stdin_watchdog, _FakeStdinClosable(), None, state, _FakeProc())
        elapsed = anyio.current_time() - start

    assert killed_pids == [4242]
    # Would be >=5s if the old hardcoded `anyio.sleep(5)` literal were still in effect.
    assert elapsed < 1.0


@pytest.mark.anyio
async def test_stdin_watchdog_logs_surviving_child_cmdline_before_kill(monkeypatch, caplog):
    """The pre-kill log must name the actual straggler (pid + cmdline), not just
    report a pid after it's already dead. Task #82 found the old post-kill,
    pid-only log useless for identifying what outlived a successful run (e.g.
    a lingering `dotnet test` process). Asserting only "some log line was
    emitted" would pass even with the identifying detail missing, so this
    checks the cmdline text itself.
    """
    import anyio
    import factory.agents.backends._pi_survivors as survivors_module
    from factory.agents.backends.pi import _stdin_watchdog

    monkeypatch.setattr(survivors_module, "PI_STDIN_CLOSE_GRACE_SECONDS", 0.01)

    class _FakeStdinClosable:
        async def aclose(self):
            pass

    class _FakeProc:
        pid = 111
        returncode = None

    class _FakeChild:
        pid = 222

        def cmdline(self):
            return ["dotnet", "test", "--filter", "Category=Unit"]

        def name(self):
            return "dotnet"

    class _FakeRoot:
        pid = 111

        def cmdline(self):
            return ["pi", "--mode", "rpc"]

        def name(self):
            return "pi"

        def children(self, recursive=True):
            return [_FakeChild()]

    state: dict = {"status": "completed"}

    with (
        patch("factory.agents.backends._pi_survivors.psutil.Process", return_value=_FakeRoot()),
        patch("factory.agents.backends._pi_stdin._kill_proc_tree"),
        caplog.at_level("WARNING", logger="factory.agents.backends.pi"),
    ):
        async with anyio.create_task_group() as tg:
            tg.start_soon(_stdin_watchdog, _FakeStdinClosable(), None, state, _FakeProc())

    survivor_lines = [r.message for r in caplog.records if "surviving pid 222" in r.message]
    assert survivor_lines, caplog.text
    assert "dotnet test --filter Category=Unit" in survivor_lines[0]


# ── format_process_for_log (task #120 — secret redaction) ───────────────────

def test_format_process_for_log_redacts_env_flag_values():
    """The `docker exec ... -e KEY=value ...` cmdline #82 started logging
    carries injected credentials as -e flags (task #120: LANGFUSE secret and
    public keys, OPENAI_API_KEY appeared in plaintext in worker logs). The
    formatted line must keep enough to identify the invocation (docker exec
    running pi) without ever printing a secret value.
    """
    from factory.agents.backends.pi import format_process_for_log

    argv = [
        "docker", "exec", "-w", "/workspace/repo", "-i",
        "-e", "LANGFUSE_INIT_PROJECT_SECRET_KEY=sk-lf-topsecret123",
        "-e", "OPENAI_API_KEY=sk-live-topsecret456",
        "container123", "pi", "--mode", "rpc", "--no-session",
    ]

    formatted = format_process_for_log(argv)

    assert "sk-lf-topsecret123" not in formatted
    assert "sk-live-topsecret456" not in formatted
    assert "LANGFUSE_INIT_PROJECT_SECRET_KEY=<redacted>" in formatted
    assert "OPENAI_API_KEY=<redacted>" in formatted
    assert "docker exec" in formatted
    assert "pi --mode rpc --no-session" in formatted


def test_format_process_for_log_leaves_non_env_args_untouched():
    """Args that aren't the value half of a -e/--env pair must not be mangled —
    only the secret-bearing half of an env flag is redacted."""
    from factory.agents.backends.pi import format_process_for_log

    formatted = format_process_for_log(["pi", "--mode", "rpc", "--no-session"])

    assert formatted == "pi --mode rpc --no-session"


@pytest.mark.anyio
async def test_stdin_watchdog_survivor_log_never_contains_secret_value(caplog):
    """End-to-end through the actual pre-kill log path: a survivor whose
    cmdline is the docker-exec-with-injected-secrets shape from task #120
    must never leak the secret value into the log record, even though the
    diagnostic that pid/cmdline identity provides (this is the docker exec
    running pi, not a leftover child) is preserved.
    """
    import anyio
    from factory.agents.backends.pi import _stdin_watchdog

    class _FakeStdinClosable:
        async def aclose(self):
            pass

    class _FakeProc:
        pid = 2364
        returncode = None

    class _FakeRoot:
        pid = 2364

        def cmdline(self):
            return [
                "docker", "exec", "-w", "/workspace/repo", "-i",
                "-e", "OPENAI_API_KEY=sk-live-should-not-appear",
                "container123", "pi", "--mode", "rpc", "--no-session",
            ]

        def name(self):
            return "docker"

        def children(self, recursive=True):
            return []

    state: dict = {"status": "completed"}

    with (
        patch("factory.agents.backends._pi_survivors.psutil.Process", return_value=_FakeRoot()),
        patch("factory.agents.backends._pi_stdin._kill_proc_tree"),
        caplog.at_level("WARNING", logger="factory.agents.backends.pi"),
    ):
        async with anyio.create_task_group() as tg:
            tg.start_soon(_stdin_watchdog, _FakeStdinClosable(), None, state, _FakeProc())

    assert "sk-live-should-not-appear" not in caplog.text
    assert "OPENAI_API_KEY=<redacted>" in caplog.text


# ── _send_stdin timeout propagation ──────────────────────────────────────────

class _FakeStdin:
    """Minimal async stdin stub that records sent bytes."""

    def __init__(self):
        self.sent: list[bytes] = []

    async def send(self, data: bytes):
        self.sent.append(data)


@pytest.mark.anyio
async def test_send_stdin_propagates_timeout_when_ack_never_arrives():
    """TimeoutError must propagate — not be swallowed by the OSError handler.

    Before the fix, TimeoutError (a subclass of OSError) was silently caught,
    causing the prompt to never be sent and the entire run to hang.
    """
    import anyio
    from factory.agents.backends.pi import _send_stdin

    sink = _FakeStdin()
    never_acked = anyio.Event()
    commands = [
        {"type": "set_model", "provider": "test", "modelId": "m"},
        {"type": "prompt", "message": "do stuff"},
    ]

    with pytest.raises(TimeoutError):
        await _send_stdin(sink, commands, set_model_acked=never_acked)


@pytest.mark.anyio
async def test_send_stdin_sends_prompt_after_ack():
    """When ACK fires promptly, both set_model and prompt are sent."""
    import anyio
    from factory.agents.backends.pi import _send_stdin

    sink = _FakeStdin()
    acked = anyio.Event()
    commands = [
        {"type": "set_model", "provider": "test", "modelId": "m"},
        {"type": "prompt", "message": "do stuff"},
    ]

    async with anyio.create_task_group() as tg:
        async def _ack_soon():
            await anyio.sleep(0.01)
            acked.set()
        tg.start_soon(_ack_soon)
        tg.start_soon(_send_stdin, sink, commands, acked)

    assert len(sink.sent) == 2
    assert b"set_model" in sink.sent[0]
    assert b"prompt" in sink.sent[1]


def test_a_failed_tool_call_is_traced_with_its_reason(monkeypatch, caplog):
    """A live coder failed thirty edits in a row and the trace showed only isError=True."""
    import logging
    from factory.agents.backends import _pi_events, pi as pi_mod

    monkeypatch.setattr(_pi_events, "_EVENT_TRACE", True)
    event = {"type": "tool_execution_end", "toolName": "edit", "isError": True, "toolCallId": "c1",
             "result": {"content": [{"type": "text", "text": "Could not find the exact text in t.py"}]}}
    with caplog.at_level(logging.INFO, logger=pi_mod.logger.name):
        pi_mod._trace_event(event, "tool_execution_end", set())
    assert "Could not find the exact text in t.py" in caplog.text


def test_a_run_killed_after_its_submit_was_accepted_still_succeeds():
    """The adapter's MCP server keeps pi alive past stdin close; a live coder that submitted was killed
    5s later, read as failed, and rerun five times."""
    from factory.agents.backends.pi import _build_pi_result

    killed = type("P", (), {"returncode": -9})()
    state = {"status": "completed", "text_chunks": [], "tokens": 10, "turns": 3,
             "post_submit_abort_sent": True, "killed_after_accepted_submit": True}
    assert _build_pi_result(state, [], killed, False, False).succeeded
    state["killed_after_accepted_submit"] = False
    assert not _build_pi_result(state, [], killed, False, False).succeeded
