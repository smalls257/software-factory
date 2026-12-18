"""Outbound HTTPS cycle worker loop (replaces Temporal worker)."""

from __future__ import annotations

import asyncio
import logging
import os
import signal

import httpx
from dotenv import load_dotenv

from factory._context_service_auth import context_service_auth_headers
from factory.agent_backend import set_backend
from factory.agent_workspace import sweep_orphaned_sandboxes
from factory.agents.backends.pi import PIBackend
from factory.config import context_service_url
from factory.cycle_api_client import CycleApiClient
from factory.cycle_runner import run_claimed_cycle
from factory.logging_config import (
    bootstrapped_context_url,
    configure_worker_logging,
    load_runtime_observability,
    refresh_runtime_observability_if_due,
)
from factory.github_app import get_installation_token, warn_if_classic_pat
from factory.secret_readiness import report_readiness_loop
from factory.secrets.chain import worker_secret_source
from factory.secrets.resolution import set_platform_token_provider
from factory.worker_identity import worker_id as resolve_worker_id
from factory.worker_crash_budget import CrashBudget, supervise_worker_loop

logger = logging.getLogger(__name__)

LOCAL_DOTENV_PATH: str | None = None
IDLE_BACKOFF_MIN_S = 1.0
IDLE_BACKOFF_MAX_S = 5.0


def next_idle_delay(current_delay_s: float) -> float:
    """Exponential backoff between 1s and 5s while the cycle queue is empty."""
    return min(IDLE_BACKOFF_MAX_S, max(IDLE_BACKOFF_MIN_S, current_delay_s * 2.0))



def _configure_backend() -> None:
    set_backend(PIBackend())
    logger.info("Agent backend: PI (RPC mode)")


def _install_shutdown_handlers() -> asyncio.Event:
    event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, event.set)
    return event


async def _sleep_or_shutdown(shutdown_event: asyncio.Event, delay_s: float) -> bool:
    try:
        await asyncio.wait_for(shutdown_event.wait(), timeout=delay_s)
        return True
    except TimeoutError:
        return False


async def poll_once(
    api: CycleApiClient,
    worker_id: str,
    shutdown_event: asyncio.Event,
    idle_delay_s: float,
    *,
    cycle_executor=run_claimed_cycle,
) -> tuple[bool, float]:
    """Claim and run at most one cycle; returns (ran_cycle, next_idle_delay_s)."""
    if shutdown_event.is_set():
        return False, idle_delay_s
    claim = await api.claim(worker_id)
    if claim is None:
        return False, next_idle_delay(idle_delay_s)
    if shutdown_event.is_set():
        # Orderly shutdown before node execution: do not start a sandbox or fail the
        # cycle; letting the 90s lease expire cleanly requeues it without penalty.
        logger.info(
            "Shutdown requested before executing run; releasing lease",
            extra={"run_id": claim.get("run_id"), "cycle_number": claim.get("cycle_number")},
        )
        return False, IDLE_BACKOFF_MIN_S
    target_ctx_url = bootstrapped_context_url() or os.environ.get("FACTORY_CONTEXT_SERVICE_URL", "")
    await refresh_runtime_observability_if_due(target_ctx_url, context_service_auth_headers())
    await cycle_executor(claim, api)
    return True, IDLE_BACKOFF_MIN_S


async def serve_worker_loop(
    api: CycleApiClient,
    shutdown_event: asyncio.Event,
    *,
    worker_id: str | None = None,
    idle_min_s: float = IDLE_BACKOFF_MIN_S,
    cycle_executor=run_claimed_cycle,
) -> None:
    """Poll for cycles with exponential backoff until shutdown_event is set."""
    resolved_id = worker_id or resolve_worker_id()
    delay = idle_min_s
    while not shutdown_event.is_set():
        ran, next_delay = await poll_once(
            api, resolved_id, shutdown_event, delay, cycle_executor=cycle_executor,
        )
        if shutdown_event.is_set():
            break
        if not ran:
            if await _sleep_or_shutdown(shutdown_event, delay):
                break
            delay = next_delay
        else:
            delay = idle_min_s


async def _orphan_sweep_loop(interval_seconds: float) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            sweep_orphaned_sandboxes()
        except (OSError, RuntimeError, ValueError):
            logger.warning("orphan sweep iteration failed", exc_info=True)


async def _readiness_task(worker_id: str, *, source) -> None:
    interval_s = float(os.environ.get("FACTORY_READINESS_INTERVAL_SECONDS", "60"))
    async with CycleApiClient() as api:
        await report_readiness_loop(api, interval_s, source=source, worker_id=worker_id)


async def _prepare_worker() -> None:
    load_dotenv(LOCAL_DOTENV_PATH)
    set_platform_token_provider(get_installation_token)
    worker_secret_source()  # fail at startup, not on the first claim, and pop FACTORY_SECRET_* before any child process exists
    await load_runtime_observability(context_service_url(), context_service_auth_headers())
    _configure_backend()
    sweep_orphaned_sandboxes()


def _start_background_tasks(worker_id: str) -> tuple[asyncio.Task, ...]:
    sweep_interval = float(os.environ.get("FACTORY_ORPHAN_SWEEP_INTERVAL_SECONDS", "300"))
    return (
        asyncio.create_task(_orphan_sweep_loop(sweep_interval)),
        asyncio.create_task(_readiness_task(worker_id, source=worker_secret_source())),
    )


async def main() -> None:
    await _prepare_worker()
    shutdown_event = _install_shutdown_handlers()
    worker_id = resolve_worker_id()
    warn_if_classic_pat()
    background = _start_background_tasks(worker_id)

    async def _run_once() -> None:
        async with CycleApiClient() as api:
            await serve_worker_loop(api, shutdown_event, worker_id=worker_id)

    try:
        await supervise_worker_loop(_run_once, shutdown_event, CrashBudget())
    finally:
        await _cancel_background(*background)


async def _cancel_background(*tasks: asyncio.Task) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    configure_worker_logging()
    try:
        asyncio.run(main())
    except httpx.HTTPError as exc:
        logger.error("worker_loop exited on HTTP error: %s", exc)
        raise SystemExit(1) from exc
