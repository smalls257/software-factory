"""Checks a URL answers 2xx. Reports through the check contract (passed, failed, could_not_run)."""

from __future__ import annotations

import asyncio
import time
from urllib.parse import urlsplit

import httpx

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._probe_target import PinnedTransport, ProbeRefused, check_probe_url, operator_allowed_hosts, resolve_host
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.checks.contract import CheckOutcome, StepResult, conclude, to_state_patch
from factory.failure_category import INFRA
from factory.state import FactoryState


CATALOG_NODE = CatalogNode(
    name="check_health_url",
    description=(
        "GETs a URL and reports passed when it answers 2xx, failed when it does not answer "
        "or answers otherwise, and could_not_run when no usable URL was given. "
        "Use when a loop must confirm a deployed service is up. "
        "Do not use to wait for a service to come up (it checks once) or to run a build."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "url": {"type": "string", "format": "uri"},
            "timeout_seconds": {"type": "number", "default": 10},
        },
        "required": ["url"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "healthy": {"type": "boolean"},
            "latency_ms": {"type": "integer"},
        },
    },
    declared_writes=["healthy", "latency_ms", "check_outcome", "check_report", "gate_passed", "error"],
    timeout_seconds=30,
)

REQUIRED_SECRETS: list[SecretReq] = []

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Check health URL", tags=("monitor",), secrets=REQUIRED_SECRETS,
)

_CHECK = "check_health_url"


def _step(outcome: CheckOutcome, url: str | None, status: int | None, summary: str) -> StepResult:
    return StepResult(
        name="http_get", outcome=outcome, command=("GET", url or ""), exit_code=status,
        counts={}, summary=summary, output_tail="",
    )


def _url_problem(url: object) -> str | None:
    if not url or not str(url).strip():
        return "missing required param: url"
    if "${" in str(url):
        return f"url has an unresolved placeholder: {url}"
    return None


async def _probe_verdict(url: str):
    # Resolving blocks; keep it off the event loop that runs other nodes.
    return await asyncio.to_thread(check_probe_url, url, operator_allowed_hosts(), resolve_host)


def _transport_for(url: str, verdict) -> PinnedTransport | None:
    """Connect to the address that was checked; an IP literal has nothing to re-resolve."""
    host = urlsplit(url).hostname or ""
    if verdict.addresses == (host,):
        return None
    return PinnedTransport(host, verdict.addresses[0])


def _apply_check(state: FactoryState, ctx: dict, step: StepResult) -> None:
    # Assigned after ctx is filled: the state keeps a copy, not the caller's dict.
    state.lifecycle_context = ctx
    for field, value in to_state_patch(conclude(_CHECK, [step], {})).items():
        setattr(state, field, value)


class CheckHealthUrl(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        params = ctx.get("params") or {}
        if problem := _url_problem(params.get("url")):
            ctx["healthy"] = False
            _apply_check(state, ctx, _step(CheckOutcome.COULD_NOT_RUN, params.get("url"), None, problem))
            return state
        verdict = await _probe_verdict(str(params["url"]))
        if isinstance(verdict, ProbeRefused):
            ctx["healthy"] = False
            _apply_check(state, ctx, _step(CheckOutcome.COULD_NOT_RUN, params["url"], None, verdict.reason))
            return state
        return await self._probe(state, ctx, str(params["url"]), float(params.get("timeout_seconds", 10)), _transport_for(str(params["url"]), verdict))

    async def _probe(self, state: FactoryState, ctx: dict, url: str, timeout: float, transport=None) -> FactoryState:
        start = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
                resp = await client.get(url)
        # No response at all means the service is down, which is what this check detects.
        # Nodes must never raise; the failed outcome carries the cause.
        except Exception as exc:
            ctx["latency_ms"] = int((time.monotonic() - start) * 1000)
            ctx["healthy"] = False
            _apply_check(state, ctx, _step(CheckOutcome.FAILED, url, None, f"{type(exc).__name__}: {exc}"))
            state.error_category = INFRA
            return state
        ctx["latency_ms"] = int((time.monotonic() - start) * 1000)
        ctx["healthy"] = 200 <= resp.status_code < 300
        outcome = CheckOutcome.PASSED if ctx["healthy"] else CheckOutcome.FAILED
        _apply_check(state, ctx, _step(outcome, url, resp.status_code, f"status {resp.status_code} from {url}"))
        return state


NODE_IMPL = CheckHealthUrl()
