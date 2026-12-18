"""Sandbox creation that cannot leak a sandbox when its lease is lost mid-setup.

Prevents a Black Box leak: the sandbox driver runs in a thread that cancellation cannot
stop, so a cancelled setup waits for it and tears down whatever it made.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from factory.cycle_input import LoopCycleInput

logger = logging.getLogger(__name__)
Reaper = Callable[[str | None, str | None, str | None], Awaitable[None]]


async def create_sandbox_or_reap(
    create: Callable[..., tuple[str, str]], reap: Reaper,
    inp: LoopCycleInput, env: dict[str, str], image, branch: str, egress,
) -> tuple[str, str]:
    """create runs in a thread that cancellation cannot stop, so a lost lease would leave
    the finished sandbox with nobody holding its id. Wait for the thread, then tear down what it made."""
    creating = asyncio.ensure_future(asyncio.to_thread(
        create, repo_url=inp.RepoUrl, branch=branch, env_vars=env,
        image=image, run_id=inp.RunId, egress_allowlist=egress,
    ))
    try:
        return await asyncio.shield(creating)
    except asyncio.CancelledError:
        await _reap_sandbox_in_flight(creating, reap, inp.RunId)
        raise


async def _reap_sandbox_in_flight(creating: asyncio.Future, reap: Reaper, run_id: str) -> None:
    [outcome] = await asyncio.gather(creating, return_exceptions=True)
    if isinstance(outcome, BaseException):
        logger.warning("Sandbox creation failed while setup was being cancelled: %s", outcome, extra={"run_id": run_id})
        await reap(None, None, run_id)
        return
    container_id, workspace = outcome
    await reap(container_id, workspace, run_id)
