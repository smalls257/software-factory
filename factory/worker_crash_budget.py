"""In-process crash budget for the Temporal worker's run loop.

compose's `on-failure:N` counts restarts over a container's whole lifetime, so
crashes scattered over days eventually leave factory-worker down for good. The
worker therefore absorbs runtime failures itself -- restart the run loop with
backoff, counting failures in a sliding window -- and exits non-zero only when
the window fills, so compose sees one failure per real outage, not one per blip.

Startup failures (Temporal never reachable) are NOT handled here: they exit
straight away and compose's cap rides out the dependency race. Process-level
kills (OOM, SIGKILL) cannot be caught in-process either; compose's cap is the
only backstop for those, and its lifetime-cumulative count applies to them alone.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# A Temporal frontend restart or a brief network partition kills the poller
# once or twice and heals within a minute; four in-process restarts with
# doubling backoff (2+4+8+16 s) ride that out. Five failures inside ten minutes
# means the worker cannot stay up ~2 minutes at a time -- a persistent fault,
# and restarting further in-process would only hide it. A failure older than
# ten minutes leaves the window, so ten healthy minutes clear the slate and
# sporadic crashes over days never exhaust the budget.
DEFAULT_MAX_FAILURES = 5
DEFAULT_WINDOW_S = 600.0
DEFAULT_BACKOFF_BASE_S = 2.0
# Bounded well under the window so a restart always lands inside it.
DEFAULT_BACKOFF_CAP_S = 60.0


@dataclass(frozen=True)
class CrashBudget:
    max_failures: int = DEFAULT_MAX_FAILURES
    window_s: float = DEFAULT_WINDOW_S
    backoff_base_s: float = DEFAULT_BACKOFF_BASE_S
    backoff_cap_s: float = DEFAULT_BACKOFF_CAP_S

    def __post_init__(self) -> None:
        # A zero window or budget would exit on the first blip, and a negative
        # backoff makes wait_for time out at once -- reject them at construction
        # rather than misbehave mid-incident. Zero backoff stays legal: it means
        # "restart immediately".
        for problem in self._problems():
            raise ValueError(f"invalid CrashBudget: {problem}")

    def _problems(self) -> list[str]:
        checks = [
            (self.max_failures >= 1, f"max_failures must be >= 1, got {self.max_failures}"),
            (self.window_s > 0, f"window_s must be > 0, got {self.window_s}"),
            (self.backoff_base_s >= 0, f"backoff_base_s must be >= 0, got {self.backoff_base_s}"),
            (self.backoff_cap_s >= 0, f"backoff_cap_s must be >= 0, got {self.backoff_cap_s}"),
            (self.backoff_cap_s >= self.backoff_base_s,
             f"backoff_cap_s must be >= backoff_base_s, got {self.backoff_cap_s} < {self.backoff_base_s}"),
        ]
        return [message for passed, message in checks if not passed]

    def backoff_for(self, failures_in_window: int) -> float:
        return min(self.backoff_cap_s, self.backoff_base_s * 2 ** (failures_in_window - 1))


class CrashBudgetExhausted(RuntimeError):
    """The run loop failed `max_failures` times inside `window_s`; the worker exits."""


async def supervise_worker_loop(
    run_worker_once: Callable[[], Awaitable[None]],
    shutdown_event: asyncio.Event,
    budget: CrashBudget = CrashBudget(),
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Run the worker loop until shutdown, restarting it on runtime failures
    while the crash budget lasts.

    Only `Exception` is counted: CancelledError, KeyboardInterrupt and
    SystemExit are BaseException and propagate untouched, and SIGTERM sets
    `shutdown_event`, which makes the loop return normally.
    """
    failures = _FailureWindow(budget.window_s)
    while True:
        try:
            await _run_attempt_in_own_task(run_worker_once)
            return _require_shutdown_requested(shutdown_event)
        except Exception as exc:
            failures_in_window = failures.record(clock())
            _raise_if_unrecoverable(exc, shutdown_event, failures_in_window, budget)
            logger.warning("factory-worker run loop failed; restarting within crash budget",
                           extra=_failure_fields(exc, failures_in_window, budget), exc_info=True)
        if await _shutdown_requested_during(shutdown_event, budget.backoff_for(failures_in_window)):
            return


async def _run_attempt_in_own_task(run_worker_once: Callable[[], Awaitable[None]]) -> None:
    # temporalio's Worker reports a fatal error by cancel()-ing the task that
    # entered it and never uncancel()s, so running attempts directly on the
    # supervising task would leave one stale cancel request per absorbed
    # failure. A child task per attempt takes that cancel instead; a real
    # cancel of the supervisor still reaches the child through the await.
    interrupt = await asyncio.ensure_future(_attempt_returning_interrupt(run_worker_once))
    if interrupt is not None:
        raise interrupt


async def _attempt_returning_interrupt(
    run_worker_once: Callable[[], Awaitable[None]],
) -> KeyboardInterrupt | SystemExit | None:
    # asyncio re-raises KeyboardInterrupt/SystemExit from a child task straight
    # out of the event loop, skipping the supervisor and main()'s cleanup, so
    # the interrupt is handed back and re-raised on the supervisor's stack.
    try:
        await run_worker_once()
    except (KeyboardInterrupt, SystemExit) as interrupt:
        return interrupt
    return None


def _require_shutdown_requested(shutdown_event: asyncio.Event) -> None:
    # A loop that returns on its own would exit 0, and compose's on-failure
    # would never restart it: a silent death. Make it loud instead.
    if not shutdown_event.is_set():
        raise RuntimeError("worker run loop returned without a shutdown request")


def _raise_if_unrecoverable(exc: Exception, shutdown_event: asyncio.Event,
                            failures_in_window: int, budget: CrashBudget) -> None:
    # A failure while draining after SIGTERM is not restartable -- the
    # process is leaving anyway, so surface it as the exit cause.
    if shutdown_event.is_set():
        raise exc
    if failures_in_window < budget.max_failures:
        return
    fields = _failure_fields(exc, failures_in_window, budget)
    logger.error("factory-worker crash budget exhausted; exiting non-zero", extra=fields, exc_info=exc)
    raise CrashBudgetExhausted(
        f"{failures_in_window} runtime failures within {budget.window_s:.0f}s "
        f"(budget {budget.max_failures}); last cause: {fields['cause']}"
    ) from exc


def _failure_fields(exc: Exception, failures_in_window: int, budget: CrashBudget) -> dict:
    return {
        "cause": f"{type(exc).__name__}: {exc}",
        "failures_in_window": failures_in_window,
        "max_failures": budget.max_failures,
        "window_s": budget.window_s,
    }


async def _shutdown_requested_during(shutdown_event: asyncio.Event, delay_s: float) -> bool:
    """Back off before the next restart, waking early if SIGTERM arrives."""
    try:
        await asyncio.wait_for(shutdown_event.wait(), timeout=delay_s)
    except TimeoutError:
        return False
    return True


class _FailureWindow:
    """Timestamps of recent failures; entries older than the window fall out."""

    def __init__(self, window_s: float) -> None:
        self._window_s = window_s
        self._timestamps: deque[float] = deque()

    def record(self, now: float) -> int:
        self._timestamps.append(now)
        while now - self._timestamps[0] >= self._window_s:
            self._timestamps.popleft()
        return len(self._timestamps)
