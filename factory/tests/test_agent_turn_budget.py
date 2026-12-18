"""Tests for the PI turn/wall-clock budget (task #46).

Task #46: a test_writer attempt ground for 32 minutes at ~1 tool call/75s with
no signal until the blunt outer PI_TIMEOUT_SECONDS wall finally killed it.
These tests exercise the inner budget enforced where turns are actually
observed — the event loop in factory/agents/backends/_pi_budget.py — rather than the
subprocess-level timeout.

Stubs over mocks: fake streams/state carry real-shaped values (turn counts,
elapsed seconds), no call-count assertions on internals.
"""

from __future__ import annotations

import logging

import anyio
import pytest

from factory.agents.backends.pi import PiConfigFiles
from factory.agents.backends.pi import (
    BudgetOutcome,
    PIProcessExitedEarly,
    ProcessExitOutcome,
    TurnBudget,
    TurnBudgetExceeded,
    _accumulate_state,
    _budget_outcome,
    _execute_pi,
    _record_early_exit,
    _resolve_budget_int,
    _start_pi_tasks,
    _turn_budget_watchdog,
    PIResult,
)


# ── _budget_outcome — pure decision function ──────────────────────────────────

def test_budget_outcome_none_when_under_both_limits():
    assert _budget_outcome(turns=10, max_turns=50, elapsed=60.0, wall_seconds=900) is None


def test_budget_outcome_turns_when_turn_limit_hit_first():
    outcome = _budget_outcome(turns=50, max_turns=50, elapsed=60.0, wall_seconds=900)
    assert outcome == BudgetOutcome(kind="turns", consumed=50, limit=50)


def test_budget_outcome_wall_clock_when_time_limit_hit_first():
    outcome = _budget_outcome(turns=3, max_turns=50, elapsed=900.0, wall_seconds=900)
    assert outcome == BudgetOutcome(kind="wall_clock_seconds", consumed=900.0, limit=900)


# ── TurnBudgetExceeded — names the budget, node, and amounts ─────────────────

def test_turn_budget_exceeded_names_kind_node_and_amounts():
    outcome = BudgetOutcome(kind="turns", consumed=50, limit=50)
    exc = TurnBudgetExceeded(log_label="test_writer attempt 1/2", outcome=outcome)
    message = str(exc)
    assert "test_writer attempt 1/2" in message
    assert "turns" in message
    assert "consumed=50" in message
    assert "limit=50" in message
    # Never a silent truncation reported as success.
    assert "no partial success" in message


# ── _accumulate_state — turn counting feeds the budget ────────────────────────

def test_accumulate_state_turn_end_increments_turns():
    state = {"text_chunks": [], "tokens": 0, "turns": 0, "status": "unknown"}
    _accumulate_state({"type": "turn_end", "message": {"usage": {}}}, "turn_end", state)
    _accumulate_state({"type": "turn_end", "message": {"usage": {}}}, "turn_end", state)
    assert state["turns"] == 2


# ── _resolve_budget_int — per-role config seam ────────────────────────────────

def test_resolve_budget_int_uses_default_when_absent():
    assert _resolve_budget_int({}, "PI_MAX_TURNS", 50) == 50


def test_resolve_budget_int_honors_explicit_override():
    assert _resolve_budget_int({"PI_MAX_TURNS": "12"}, "PI_MAX_TURNS", 50) == 12


def test_resolve_budget_int_raises_on_non_integer():
    with pytest.raises(ValueError, match="not-a-number"):
        _resolve_budget_int({"PI_MAX_TURNS": "not-a-number"}, "PI_MAX_TURNS", 50)


@pytest.mark.parametrize("bad_value", ["0", "-5"])
def test_resolve_budget_int_raises_on_non_positive(bad_value):
    with pytest.raises(ValueError, match=bad_value):
        _resolve_budget_int({"PI_MAX_TURNS": bad_value}, "PI_MAX_TURNS", 50)


# ── _turn_budget_watchdog — the loop that actually enforces the budget ───────

@pytest.mark.anyio
async def test_watchdog_cancels_scope_when_turn_budget_exhausted():
    """Requirement 1: budget exhaustion terminates the attempt and records
    a failure naming the budget (turns) and the node (log_label)."""
    state = {"turns": 0, "status": "unknown"}
    budget = TurnBudget(max_turns=3, wall_seconds=900)
    scope = anyio.CancelScope()

    with scope:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_turn_budget_watchdog, state, budget, __import__("time").monotonic(), scope, "test_writer attempt 1/1")
            for _ in range(3):
                await anyio.sleep(0.05)
                state["turns"] += 1

    assert scope.cancel_called
    assert state["status"] == "budget_exceeded"
    assert state["budget_outcome"].kind == "turns"
    assert state["budget_outcome"].limit == 3


@pytest.mark.anyio
async def test_watchdog_cancels_scope_when_wall_clock_exhausted():
    import time
    state = {"turns": 0, "status": "unknown"}
    budget = TurnBudget(max_turns=1000, wall_seconds=0)  # exhausted immediately
    scope = anyio.CancelScope()

    with scope:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_turn_budget_watchdog, state, budget, time.monotonic() - 1, scope, "coder attempt 1/1")
            await anyio.sleep(0.1)

    assert scope.cancel_called
    assert state["budget_outcome"].kind == "wall_clock_seconds"


@pytest.mark.anyio
async def test_watchdog_leaves_healthy_run_untouched():
    """Requirement 2: a run under budget is untouched — no cancellation,
    no status mutation beyond what the run itself reports."""
    import time
    state = {"turns": 5, "status": "unknown"}
    budget = TurnBudget(max_turns=50, wall_seconds=900)
    scope = anyio.CancelScope()

    with scope:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_turn_budget_watchdog, state, budget, time.monotonic(), scope, "coder attempt 1/1")
            await anyio.sleep(0.15)
            state["status"] = "completed"  # PI finished on its own

    assert not scope.cancel_called
    assert state["status"] == "completed"
    assert "budget_outcome" not in state


@pytest.mark.anyio
async def test_watchdog_warns_at_ninety_percent_threshold(caplog):
    """Requirement 3: the 90% warning fires at the right threshold, naming
    turns consumed — the stall Sensor task #46 lacked."""
    import time
    state = {"turns": 45, "status": "unknown"}  # 45/50 = 90%
    budget = TurnBudget(max_turns=50, wall_seconds=900)
    scope = anyio.CancelScope()

    with caplog.at_level(logging.INFO, logger="factory.agents.backends.pi"):
        with scope:
            async with anyio.create_task_group() as tg:
                tg.start_soon(_turn_budget_watchdog, state, budget, time.monotonic(), scope, "test_writer attempt 1/1")
                await anyio.sleep(0.15)
                state["status"] = "completed"

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any("90%" in r.message and "45/50" in r.message for r in warnings)


@pytest.mark.anyio
async def test_watchdog_does_not_warn_ninety_percent_below_threshold(caplog):
    """A run at 50% consumption must not yet fire the 90% warning."""
    import time
    state = {"turns": 25, "status": "unknown"}  # 25/50 = 50%
    budget = TurnBudget(max_turns=50, wall_seconds=900)
    scope = anyio.CancelScope()

    with caplog.at_level(logging.INFO, logger="factory.agents.backends.pi"):
        with scope:
            async with anyio.create_task_group() as tg:
                tg.start_soon(_turn_budget_watchdog, state, budget, time.monotonic(), scope, "test_writer attempt 1/1")
                await anyio.sleep(0.15)
                state["status"] = "completed"

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert not any("90%" in r.message for r in warnings)
    infos = [r for r in caplog.records if r.levelno == logging.INFO]
    assert any("50%" in r.message for r in infos)


# ── _turn_budget_watchdog — must also observe the process, not only the event
# stream (task #65): a killed/crashed pi never emits agent_end, so state
# stayed "unknown" for the full outer wall-clock budget before this fix. ────

class _FakeProc:
    """Real-shaped stand-in for anyio's Process — only returncode/pid matter
    to the watchdog, so that's all this carries (stubs over mocks)."""

    def __init__(self, returncode=None, pid=4242):
        self.returncode = returncode
        self.pid = pid


@pytest.mark.anyio
async def test_watchdog_ends_promptly_when_process_already_exited():
    """The elapsed-time assertion is the whole point of task #65: a dead
    process must not wait out the (generous, healthy) budget to be noticed."""
    import time
    # A crashed/killed pi closes stdout immediately, so _pipe_stdout's drain
    # (EOF) completes right away too — stdout_drained=True here mirrors that,
    # not the still-draining race the tests below exercise.
    state = {"turns": 0, "status": "unknown", "stdout_drained": True}
    budget = TurnBudget(max_turns=50, wall_seconds=900)
    scope = anyio.CancelScope()
    proc = _FakeProc(returncode=17)

    start = time.monotonic()
    with scope:
        async with anyio.create_task_group() as tg:
            tg.start_soon(
                _turn_budget_watchdog, state, budget, time.monotonic(), scope,
                "coder attempt 1/1", proc, ["boom: bad config"],
            )
    elapsed = time.monotonic() - start

    assert elapsed < 1.0, (
        f"watchdog took {elapsed:.2f}s to notice a dead process — should be "
        "near-instant, not bounded by the turn/wall-clock budget"
    )
    assert scope.cancel_called
    assert state["status"] == "process_exited"
    assert state["process_exit_outcome"].returncode == 17
    assert "bad config" in state["process_exit_outcome"].stderr_tail


@pytest.mark.anyio
async def test_watchdog_still_reports_turn_budget_when_process_still_running():
    """Regression guard: the process-exit check must not swallow a genuine
    turn-budget exhaustion while pi is still alive and simply out of turns."""
    import time
    state = {"turns": 0, "status": "unknown"}
    budget = TurnBudget(max_turns=3, wall_seconds=900)
    scope = anyio.CancelScope()
    proc = _FakeProc(returncode=None)  # still running

    with scope:
        async with anyio.create_task_group() as tg:
            tg.start_soon(
                _turn_budget_watchdog, state, budget, time.monotonic(), scope,
                "test_writer attempt 1/1", proc, [],
            )
            for _ in range(3):
                await anyio.sleep(0.05)
                state["turns"] += 1

    assert scope.cancel_called
    assert state["status"] == "budget_exceeded"
    assert state["budget_outcome"].kind == "turns"


@pytest.mark.anyio
async def test_watchdog_still_reports_wall_clock_when_process_still_running():
    """Regression guard: same as above for the wall-clock budget path."""
    import time
    state = {"turns": 0, "status": "unknown"}
    budget = TurnBudget(max_turns=1000, wall_seconds=0)  # exhausted immediately
    scope = anyio.CancelScope()
    proc = _FakeProc(returncode=None)

    with scope:
        async with anyio.create_task_group() as tg:
            tg.start_soon(
                _turn_budget_watchdog, state, budget, time.monotonic() - 1, scope,
                "coder attempt 1/1", proc, [],
            )
            await anyio.sleep(0.1)

    assert scope.cancel_called
    assert state["status"] == "budget_exceeded"
    assert state["budget_outcome"].kind == "wall_clock_seconds"


@pytest.mark.anyio
async def test_watchdog_leaves_healthy_run_untouched_when_process_still_running():
    """A normal completion (pi alive, then reports "completed" itself) must
    be unaffected by the new process-exit check."""
    import time
    state = {"turns": 5, "status": "unknown"}
    budget = TurnBudget(max_turns=50, wall_seconds=900)
    scope = anyio.CancelScope()
    proc = _FakeProc(returncode=None)

    with scope:
        async with anyio.create_task_group() as tg:
            tg.start_soon(
                _turn_budget_watchdog, state, budget, time.monotonic(), scope,
                "coder attempt 1/1", proc, [],
            )
            await anyio.sleep(0.15)
            state["status"] = "completed"  # PI finished on its own

    assert not scope.cancel_called
    assert state["status"] == "completed"
    assert "process_exit_outcome" not in state


# ── _record_early_exit — reaping the child is not proof stdout is drained ────
# (fix-i5): proc.returncode is set the instant the OS reaps the child —
# independent of whether _pipe_stdout has finished parsing the buffered
# trailing bytes (which may still hold an unprocessed agent_end). Declaring
# "process_exited" on returncode alone races a healthy 0-exit completion and
# reports it as PIProcessExitedEarly. The guard must also require proof that
# stdout draining reached EOF — only then does "no terminal status" mean the
# run genuinely never finished, rather than our reader task not having had a
# turn yet.

def test_record_early_exit_false_while_stdout_still_draining():
    """The regression under test: process reaped (returncode=0) but
    _pipe_stdout has not reached EOF — agent_end may still be sitting in the
    unparsed buffer. Must not declare an early exit."""
    state = {"status": "unknown"}  # stdout_drained absent == still draining
    proc = _FakeProc(returncode=0)
    assert _record_early_exit(state, proc, []) is False
    assert state["status"] == "unknown"


def test_record_early_exit_true_once_stdout_drained_and_still_no_terminal_status():
    """#65's case preserved: pi crashed, stdout hit EOF immediately (no
    agent_end ever coming), so the drain is genuinely complete and the exit
    really is early."""
    state = {"status": "unknown", "stdout_drained": True}
    proc = _FakeProc(returncode=17)
    assert _record_early_exit(state, proc, ["boom: bad config"]) is True
    assert state["status"] == "process_exited"
    assert state["process_exit_outcome"].returncode == 17


def test_record_early_exit_false_when_process_still_running_even_if_drained():
    """Draining alone proves nothing while the child is still alive."""
    state = {"status": "unknown", "stdout_drained": True}
    proc = _FakeProc(returncode=None)
    assert _record_early_exit(state, proc, []) is False


@pytest.mark.anyio
async def test_watchdog_does_not_report_early_exit_for_successful_run_racing_drain():
    """fix-i5 regression: a process reaped (returncode=0) before _pipe_stdout
    finishes draining its trailing agent_end must not be reported as
    PIProcessExitedEarly — it succeeded. The race is made deterministic (no
    timing luck) by setting returncode up front, exactly as the OS reaper can
    beat our async stdout consumer to it, then flipping stdout_drained/status
    on a later tick to simulate the drain — and therefore the real
    completion — finishing after the watchdog's first poll."""
    import time
    state = {"turns": 3, "status": "unknown"}  # stdout_drained absent — draining
    budget = TurnBudget(max_turns=50, wall_seconds=900)
    scope = anyio.CancelScope()
    proc = _FakeProc(returncode=0)  # reaped already — the race window

    with scope:
        async with anyio.create_task_group() as tg:
            tg.start_soon(
                _turn_budget_watchdog, state, budget, time.monotonic(), scope,
                "coder attempt 1/1", proc, [],
            )
            await anyio.sleep(0.05)
            # _pipe_stdout finishes draining and had in fact found agent_end
            # in the trailing buffered bytes — a genuinely successful run.
            state["stdout_drained"] = True
            state["status"] = "completed"

    assert not scope.cancel_called
    assert state["status"] == "completed"
    assert "process_exit_outcome" not in state


# ── _execute_pi — early process exit propagates as a distinct failure ────────

def test_execute_pi_raises_process_exited_early_when_result_carries_outcome(monkeypatch):
    """End-to-end: a process that died before completing must surface as
    PIProcessExitedEarly naming the real exit code — not a budget-exhaustion
    verdict it never actually reached (task #65)."""
    from factory.agents.backends import pi

    outcome = ProcessExitOutcome(returncode=17, stderr_tail="boom: bad config")
    early_exit_result = PIResult(
        text="", tokens=0, status="process_exited", returncode=17, raw_stderr="boom: bad config",
        process_exit_outcome=outcome,
    )
    monkeypatch.setattr(pi, "_render_recipe", lambda *a, **k: ("sys", "task"))
    monkeypatch.setattr(pi, "_write_pi_config", lambda *a, **k: PiConfigFiles())
    monkeypatch.setattr(pi, "_build_invocation", lambda *a, **k: (["pi"], "/ws", {}))
    monkeypatch.setattr(pi, "_run_subprocess", lambda *a, **k: early_exit_result)

    with pytest.raises(PIProcessExitedEarly) as exc_info:
        pi.run_pi_direct(
            system_prompt="sys", task_prompt="task", workspace="/ws",
            log_label="coder attempt 1/1",
        )

    message = str(exc_info.value)
    assert "exited with code 17" in message
    assert "before completing" in message
    assert "coder attempt 1/1" in message


# ── _start_pi_tasks — the watchdog must actually be scheduled ────────────────

class _RecordingTaskGroup:
    """Fake task group that records what _start_pi_tasks schedules, without
    running anything. The 18 unit tests above all exercise _turn_budget_watchdog
    directly and prove nothing about whether the real call site starts it —
    this closes that gap by asserting on the scheduling call itself."""

    def __init__(self):
        self.scheduled: list[tuple] = []

    def start_soon(self, func, *args):
        self.scheduled.append((func, args))


@pytest.mark.anyio
async def test_start_pi_tasks_schedules_the_turn_budget_watchdog():
    """Requirement: the per-attempt budget (task #46 fix) only enforces
    anything if _start_pi_tasks actually starts _turn_budget_watchdog.
    Deleting that tg.start_soon(...) line leaves every other budget test
    green, so wiring must be checked at this call site directly."""
    import types

    tg = _RecordingTaskGroup()
    budget = TurnBudget(max_turns=50, wall_seconds=900)
    scope = anyio.CancelScope()
    fake_proc = types.SimpleNamespace(stdin=object(), stdout=object(), stderr=object())

    _start_pi_tasks(
        tg, proc=fake_proc, commands=[], callback=None, state={"turns": 0},
        stderr_lines=[], output_file=None, budget=budget, budget_scope=scope,
        log_label="test_writer attempt 1/1",
    )

    scheduled_funcs = [func for func, _args in tg.scheduled]
    assert _turn_budget_watchdog in scheduled_funcs, (
        "expected _turn_budget_watchdog among the tasks _start_pi_tasks "
        f"schedules; got {[f.__name__ for f in scheduled_funcs]}"
    )

    watchdog_args = next(args for func, args in tg.scheduled if func is _turn_budget_watchdog)
    assert watchdog_args[0] is budget or watchdog_args[1] is budget, (
        "watchdog must be scheduled with the same TurnBudget passed to _start_pi_tasks"
    )
    assert scope in watchdog_args, "watchdog must be scheduled with the cancel scope it cancels"


# ── _execute_pi — budget exhaustion propagates as a normal node failure ──────

def test_execute_pi_raises_turn_budget_exceeded_when_result_carries_outcome(monkeypatch):
    """Requirement 1 end-to-end: exhaustion must surface as a distinct
    TurnBudgetExceeded (not a generic timeout, not a truncated success)."""
    from factory.agents.backends import pi

    outcome = BudgetOutcome(kind="turns", consumed=50, limit=50)
    budget_result = PIResult(
        text="partial output before the stall", tokens=500, status="budget_exceeded",
        returncode=1, raw_stderr="", budget_outcome=outcome,
    )
    monkeypatch.setattr(pi, "_render_recipe", lambda *a, **k: ("sys", "task"))
    monkeypatch.setattr(pi, "_write_pi_config", lambda *a, **k: PiConfigFiles())
    monkeypatch.setattr(pi, "_build_invocation", lambda *a, **k: (["pi"], "/ws", {}))
    monkeypatch.setattr(pi, "_run_subprocess", lambda *a, **k: budget_result)

    with pytest.raises(TurnBudgetExceeded) as exc_info:
        pi.run_pi_direct(
            system_prompt="sys", task_prompt="task", workspace="/ws",
            log_label="test_writer attempt 1/1",
        )

    assert "test_writer attempt 1/1" in str(exc_info.value)
    assert "turns" in str(exc_info.value)


def test_execute_pi_returns_normally_when_under_budget(monkeypatch):
    """Requirement 2 end-to-end: a healthy result (no budget_outcome) must
    return normally — the budget must never interfere with a clean run."""
    from factory.agents.backends import pi

    healthy = PIResult(text="done", tokens=100, status="completed", returncode=0, raw_stderr="")
    monkeypatch.setattr(pi, "_render_recipe", lambda *a, **k: ("sys", "task"))
    monkeypatch.setattr(pi, "_write_pi_config", lambda *a, **k: PiConfigFiles())
    monkeypatch.setattr(pi, "_build_invocation", lambda *a, **k: (["pi"], "/ws", {}))
    monkeypatch.setattr(pi, "_run_subprocess", lambda *a, **k: healthy)

    result = pi.run_pi_direct(system_prompt="sys", task_prompt="task", workspace="/ws")

    assert result is healthy
    assert result.succeeded


def test_execute_pi_passes_role_configured_budget_to_run_subprocess(monkeypatch):
    """Requirement: budget is configurable per role via env (the same seam
    build_role_env already uses for PI_MODEL/PI_PROVIDER)."""
    from factory.agents.backends import pi

    captured: dict = {}

    def _fake_run_subprocess(cmd, commands, *, cwd, env, callback, budget, log_label, isolation=None, output_file=None, terminal_tool_name=None):
        captured["budget"] = budget
        return PIResult(text="done", tokens=1, status="completed", returncode=0, raw_stderr="")

    monkeypatch.setattr(pi, "_render_recipe", lambda *a, **k: ("sys", "task"))
    monkeypatch.setattr(pi, "_write_pi_config", lambda *a, **k: PiConfigFiles())
    monkeypatch.setattr(pi, "_build_invocation", lambda *a, **k: (["pi"], "/ws", {}))
    monkeypatch.setattr(pi, "_run_subprocess", _fake_run_subprocess)

    pi.run_pi_direct(
        system_prompt="sys", task_prompt="task", workspace="/ws",
        env={"PI_MAX_TURNS": "7", "PI_TURN_BUDGET_SECONDS": "42"},
    )

    assert captured["budget"] == TurnBudget(max_turns=7, wall_seconds=42)


@pytest.mark.anyio
async def test_watchdog_stops_a_run_whose_extension_did_not_load():
    """pi warns and runs on without an -e extension that throws; a live sandbox coder ran with
    unbounded bash that way. The attempt must stop and name the line pi printed."""
    import time
    from factory.agents.backends.pi import PIExtensionNotLoaded, PIResult, _build_pi_result

    failure = 'Failed to load extension "/x/engine_tools.ts": FACTORY_BASH_DEFAULT_TIMEOUT_SECONDS must be ...'
    state = {"turns": 0, "status": "unknown", "text_chunks": [], "tokens": 0}
    scope = anyio.CancelScope()
    with anyio.fail_after(5), scope:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_turn_budget_watchdog, state, TurnBudget(max_turns=50, wall_seconds=900),
                          time.monotonic(), scope, "coder attempt 1/1", None, ["Warning: x\n", failure + "\n"])

    assert scope.cancel_called and state["status"] == "extension_failed"
    result = _build_pi_result(state, [failure], type("P", (), {"returncode": None})(), False, False)
    assert isinstance(result, PIResult) and result.extension_failure == failure and not result.succeeded
    assert issubclass(PIExtensionNotLoaded, RuntimeError)
