"""Tell the orchestrator which secret NAMES this worker holds.

Violation prevented: Black Box. Without a report, "run needs a secret the worker lacks" is only
discoverable when a run fails. Values never enter the body: the control plane stores names only.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx

from factory.github_app import active_auth_mode, configured_identities, has_codespaces_token
from factory.secrets.reference import PLATFORM_SECRETS
from factory.secrets.source import SecretSource

logger = logging.getLogger(__name__)

MAX_REPORTED_NAMES = 256  # the orchestrator rejects larger reports
FIRST_RETRY_DELAY_S = 2.0


def readiness_report(source: SecretSource, worker_id: str) -> dict:
    github = _github_block()
    return {
        "worker_id": worker_id,
        "secret_names": _reported_names(source, github),
        "github": github,
        "sources": [part for part in source.describe().split(",") if part],
    }


def _github_block() -> dict:
    return {
        "mode": active_auth_mode(),
        "identities": configured_identities(),
        "codespaces": has_codespaces_token(),
    }


def _reported_names(source: SecretSource, github: dict) -> list[str]:
    names = set(source.names())
    if "primary" in github["identities"]:
        names |= PLATFORM_SECRETS
    return sorted(names)[:MAX_REPORTED_NAMES]


async def report_readiness_loop(
    api,
    interval_s: float,
    *,
    source: SecretSource,
    worker_id: str,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Report at startup, then every interval; an orchestrator outage must not stop a worker that can serve cycles."""
    retry_delay_s = FIRST_RETRY_DELAY_S
    while True:
        reported = await _report_once(api, readiness_report(source, worker_id))
        if reported:
            retry_delay_s = FIRST_RETRY_DELAY_S
            await sleep(interval_s)
        else:
            # The worker often boots before the orchestrator; waiting a full interval would leave Studio blank.
            await sleep(min(retry_delay_s, interval_s))
            retry_delay_s *= 2


async def _report_once(api, body: dict) -> bool:
    try:
        await api.report_readiness(body)
    except httpx.HTTPStatusError as exc:
        logger.warning("readiness report rejected: HTTP %s", exc.response.status_code)
        return False
    except httpx.HTTPError as exc:
        logger.warning("readiness report failed: %s", exc)
        return False
    return True
