"""The worker's in-process crash budget: runtime failures after the worker was
healthy restart the run loop with backoff until N failures land inside a
sliding window, then the worker exits non-zero exactly once."""

from __future__ import annotations

import asyncio
import logging

import pytest

from factory.worker_crash_budget import (
    CrashBudget,
    CrashBudgetExhausted,
    supervise_worker_loop,
)

# Zero backoff keeps every test free of real sleeps; backoff_for is tested directly.
_INSTANT = dict(backoff_base_s=0.0, backoff_cap_s=0.0)


class _ScriptedRun:
    """Stub run loop: each call pops the next outcome. An exception is raised;
    the string "shutdown" sets the shutdown event and returns, as SIGTERM does."""

    def __init__(self, outcomes: list, shutdown_event: asyncio.Event, clock: "_Clock",
                 advance_s: list[float] | None = None) -> None:
        self._outcomes = list(outcomes)
        self._shutdown_event = shutdown_event
        self._clock = clock
        self._advance_s = list(advance_s or [])
        self.calls = 0

    async def __call__(self) -> None:
        self.calls += 1
        if self._advance_s:
            self._clock.now += self._advance_s.pop(0)
        outcome = self._outcomes.pop(0)
        if outcome == "shutdown":
            self._shutdown_event.set()
            return
        raise outcome


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_failure_within_budget_restarts_the_loop_and_logs_a_warning(caplog):
    shutdown, clock = asyncio.Event(), _Clock()
    dropped = ConnectionResetError("temporal stream reset")
    run = _ScriptedRun([dropped, "shutdown"], shutdown, clock)

    with caplog.at_level("WARNING", logger="factory.worker_crash_budget"):
        await supervise_worker_loop(run, shutdown, CrashBudget(max_failures=5, window_s=600, **_INSTANT), clock)

    assert run.calls == 2
    [warning] = caplog.records
    assert warning.levelname == "WARNING"
    assert warning.exc_info[1] is dropped
    assert warning.failures_in_window == 1
    assert warning.max_failures == 5
    assert "ConnectionResetError" in warning.cause


async def test_exhausting_the_budget_exits_with_an_explicit_error(caplog):
    shutdown, clock = asyncio.Event(), _Clock()
    failures = [RuntimeError(f"poller died #{n}") for n in range(1, 4)]
    run = _ScriptedRun(failures, shutdown, clock)

    with (
        caplog.at_level("WARNING", logger="factory.worker_crash_budget"),
        pytest.raises(CrashBudgetExhausted, match="3 runtime failures within 600s") as raised,
    ):
        await supervise_worker_loop(run, shutdown, CrashBudget(max_failures=3, window_s=600, **_INSTANT), clock)

    assert raised.value.__cause__ is failures[-1]
    assert [r.levelname for r in caplog.records] == ["WARNING", "WARNING", "ERROR"]
    final = caplog.records[-1]
    assert "poller died #3" in final.cause
    assert (final.failures_in_window, final.max_failures, final.window_s) == (3, 3, 600)


async def test_failures_older_than_the_window_stop_counting():
    """Sporadic crashes spread over days never exhaust the budget -- the
    property compose's lifetime-cumulative on-failure:N lacks."""
    shutdown, clock = asyncio.Event(), _Clock()
    outcomes = [RuntimeError("blip")] * 6 + ["shutdown"]
    # Each failure lands a full window after the previous one.
    run = _ScriptedRun(outcomes, shutdown, clock, advance_s=[0, 601, 601, 601, 601, 601, 0])

    await supervise_worker_loop(run, shutdown, CrashBudget(max_failures=2, window_s=600, **_INSTANT), clock)

    assert run.calls == 7


async def test_failures_inside_the_window_still_accumulate():
    shutdown, clock = asyncio.Event(), _Clock()
    run = _ScriptedRun([RuntimeError("a"), RuntimeError("b")], shutdown, clock, advance_s=[0, 599])

    with pytest.raises(CrashBudgetExhausted):
        await supervise_worker_loop(run, shutdown, CrashBudget(max_failures=2, window_s=600, **_INSTANT), clock)


async def test_sigterm_shutdown_returns_cleanly_without_counting(caplog):
    shutdown, clock = asyncio.Event(), _Clock()
    run = _ScriptedRun(["shutdown"], shutdown, clock)

    with caplog.at_level("WARNING", logger="factory.worker_crash_budget"):
        await supervise_worker_loop(run, shutdown, CrashBudget(**_INSTANT), clock)

    assert run.calls == 1
    assert caplog.records == []


@pytest.mark.parametrize("interrupt", [asyncio.CancelledError(), KeyboardInterrupt()])
async def test_cancellation_and_interrupt_propagate_without_counting(caplog, interrupt):
    shutdown, clock = asyncio.Event(), _Clock()
    run = _ScriptedRun([interrupt], shutdown, clock)

    with (
        caplog.at_level("WARNING", logger="factory.worker_crash_budget"),
        pytest.raises(type(interrupt)),
    ):
        await supervise_worker_loop(run, shutdown, CrashBudget(**_INSTANT), clock)

    assert caplog.records == []


async def test_failure_while_draining_after_sigterm_is_raised_not_restarted():
    shutdown, clock = asyncio.Event(), _Clock()
    drain_failure = RuntimeError("drain failed")

    async def fail_during_drain() -> None:
        shutdown.set()
        raise drain_failure

    with pytest.raises(RuntimeError) as raised:
        await supervise_worker_loop(fail_during_drain, shutdown, CrashBudget(**_INSTANT), clock)
    assert raised.value is drain_failure


async def test_sigterm_during_backoff_stops_without_another_run():
    shutdown, clock = asyncio.Event(), _Clock()
    calls = 0

    async def poller_dies() -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("poller died")

    class _SigtermOnRestartWarning(logging.Handler):
        # The warning is the last thing logged before backoff begins; the
        # scheduled set lands once the supervisor is parked in the backoff wait.
        def emit(self, record: logging.LogRecord) -> None:
            asyncio.get_running_loop().call_soon(shutdown.set)

    budget_logger = logging.getLogger("factory.worker_crash_budget")
    handler = _SigtermOnRestartWarning(level=logging.WARNING)
    budget_logger.addHandler(handler)
    try:
        budget = CrashBudget(max_failures=5, window_s=600, backoff_base_s=3600, backoff_cap_s=3600)
        await asyncio.wait_for(supervise_worker_loop(poller_dies, shutdown, budget, clock), timeout=5)
    finally:
        budget_logger.removeHandler(handler)

    assert calls == 1


async def test_a_run_loop_that_returns_without_shutdown_is_an_error():
    """Returning normally would exit 0 and compose's on-failure would never
    restart it -- a silent death. It must fail loudly instead."""
    async def returns_early() -> None:
        return None

    with pytest.raises(RuntimeError, match="without a shutdown request"):
        await supervise_worker_loop(returns_early, asyncio.Event(), CrashBudget(**_INSTANT), _Clock())


def test_backoff_doubles_per_failure_in_window_and_caps():
    budget = CrashBudget(backoff_base_s=2, backoff_cap_s=10)
    assert [budget.backoff_for(n) for n in (1, 2, 3, 4)] == [2, 4, 8, 10]


class _TemporalioLikeWorker:
    """Mimics temporalio's Worker.__aenter__: a fatal error is delivered by
    cancel()-ing the task that entered the context, then re-raised from
    __aexit__ -- and the cancel request is never uncancel()-ed."""

    def __init__(self, error: Exception) -> None:
        self._error = error
        self._raised: Exception | None = None

    async def __aenter__(self):
        entering_task = asyncio.current_task()

        async def die_fatally() -> None:
            await asyncio.sleep(0)
            self._raised = self._error
            entering_task.cancel()

        self._runner = asyncio.create_task(die_fatally())
        return self

    async def __aexit__(self, exc_type, *rest) -> None:
        self._runner.cancel()
        if exc_type is asyncio.CancelledError and self._raised:
            raise self._raised


async def test_absorbed_worker_failures_leave_no_stale_cancel_on_the_supervisor():
    shutdown, clock = asyncio.Event(), _Clock()
    attempts = 0

    async def temporalio_attempt() -> None:
        nonlocal attempts
        attempts += 1
        if attempts > 3:
            shutdown.set()
            return
        async with _TemporalioLikeWorker(RuntimeError(f"fatal {attempts}")):
            await asyncio.Event().wait()

    await supervise_worker_loop(temporalio_attempt, shutdown, CrashBudget(**_INSTANT), clock)

    assert attempts == 4
    assert asyncio.current_task().cancelling() == 0


async def test_external_cancel_of_the_supervisor_stops_it_without_counting(caplog):
    shutdown, clock = asyncio.Event(), _Clock()
    attempt_started = asyncio.Event()

    async def serve_forever() -> None:
        attempt_started.set()
        await asyncio.Event().wait()

    with caplog.at_level("WARNING", logger="factory.worker_crash_budget"):
        supervisor = asyncio.create_task(
            supervise_worker_loop(serve_forever, shutdown, CrashBudget(**_INSTANT), clock))
        await attempt_started.wait()
        supervisor.cancel()
        with pytest.raises(asyncio.CancelledError):
            await supervisor

    assert caplog.records == []


@pytest.mark.parametrize("bad, message", [
    (dict(max_failures=0), "max_failures must be >= 1"),
    (dict(window_s=0), "window_s must be > 0"),
    (dict(window_s=-5), "window_s must be > 0"),
    (dict(backoff_base_s=-1), "backoff_base_s must be >= 0"),
    (dict(backoff_cap_s=-1), "backoff_cap_s must be >= 0"),
    (dict(backoff_base_s=10, backoff_cap_s=5), "backoff_cap_s must be >= backoff_base_s"),
])
def test_an_unusable_budget_is_rejected_at_construction(bad, message):
    with pytest.raises(ValueError, match=message):
        CrashBudget(**bad)
