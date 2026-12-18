"""Fast unit tests for factory/worker_loop.py polling, backoff, and SIGTERM handling."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from factory.cycle_api_client import CycleApiClient
from factory.worker_loop import (
    IDLE_BACKOFF_MAX_S,
    IDLE_BACKOFF_MIN_S,
    next_idle_delay,
    poll_once,
    serve_worker_loop,
)


def test_next_idle_delay_doubles_and_caps_at_5s():
    assert next_idle_delay(1.0) == 2.0
    assert next_idle_delay(2.0) == 4.0
    assert next_idle_delay(4.0) == 5.0
    assert next_idle_delay(5.0) == IDLE_BACKOFF_MAX_S


@pytest.mark.asyncio
async def test_poll_once_handles_204_empty_queue_with_backoff():
    api = CycleApiClient(
        base_url="http://orch.test",
        client=httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(204))),
    )
    shutdown = asyncio.Event()

    ran, next_delay = await poll_once(api, "w1", shutdown, IDLE_BACKOFF_MIN_S)

    assert ran is False
    assert next_delay == 2.0


@pytest.mark.asyncio
async def test_poll_once_resets_backoff_after_claimed_cycle():
    claim_body = {"run_id": "r1", "cycle_number": 0, "lease_token": "tok"}
    api = CycleApiClient(
        base_url="http://orch.test",
        client=httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=claim_body))),
    )
    executed: list[str] = []

    async def fake_exec(claim, _api):
        executed.append(claim["run_id"])
        return "ok"

    shutdown = asyncio.Event()
    ran, next_delay = await poll_once(api, "w1", shutdown, 5.0, cycle_executor=fake_exec)

    assert ran is True
    assert executed == ["r1"]
    assert next_delay == IDLE_BACKOFF_MIN_S


@pytest.mark.asyncio
async def test_sigterm_before_execution_yields_claim_without_running():
    claim_body = {"run_id": "r1", "cycle_number": 0, "lease_token": "tok"}
    shutdown = asyncio.Event()

    def handler(_request):
        # Simulate SIGTERM arriving while the claim HTTP call was in flight.
        shutdown.set()
        return httpx.Response(200, json=claim_body)

    api = CycleApiClient(
        base_url="http://orch.test",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    executed: list[str] = []

    async def fail_if_called(claim, _api):
        executed.append(claim["run_id"])
        return "ok"

    ran, _ = await poll_once(api, "w1", shutdown, 1.0, cycle_executor=fail_if_called)

    assert ran is False
    assert executed == []


@pytest.mark.asyncio
async def test_serve_worker_loop_applies_backoff_and_stops_on_shutdown():
    responses = [httpx.Response(204), httpx.Response(204), httpx.Response(204)]
    shutdown = asyncio.Event()
    calls = 0

    def handler(_request):
        nonlocal calls
        calls += 1
        if calls >= 3:
            shutdown.set()
        return responses[min(calls - 1, len(responses) - 1)]

    api = CycleApiClient(
        base_url="http://orch.test",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    await serve_worker_loop(api, shutdown, worker_id="w1", idle_min_s=0.005)

    assert calls == 3


@pytest.mark.asyncio
async def test_poll_once_refreshes_observability_before_running_claimed_cycle(monkeypatch):
    import factory.worker_loop as wl

    claim_body = {"run_id": "r-obs", "cycle_number": 0, "lease_token": "tok"}
    api = CycleApiClient(
        base_url="http://orch.test",
        client=httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=claim_body))),
    )
    events: list[str] = []
    monkeypatch.setattr(wl, "bootstrapped_context_url", lambda: "")
    monkeypatch.setenv("FACTORY_CONTEXT_SERVICE_URL", "http://context-service:8090")

    async def fake_refresh(url, headers, **_kwargs):
        assert url == "http://context-service:8090"
        events.append("refresh")

    async def fake_exec(claim, _api):
        events.append(f"exec:{claim['run_id']}")
        return "ok"

    monkeypatch.setattr(wl, "refresh_runtime_observability_if_due", fake_refresh)
    ran, _ = await poll_once(api, "w1", asyncio.Event(), 1.0, cycle_executor=fake_exec)

    assert ran is True
    assert events == ["refresh", "exec:r-obs"]


@pytest.mark.asyncio
async def test_main_wiring_reports_readiness_with_the_workers_own_id(monkeypatch):
    from factory import worker_loop
    seen: dict = {}

    async def fake_loop(api, interval_s, *, source, worker_id, sleep=None):
        seen.update(interval_s=interval_s, source=source, worker_id=worker_id)

    monkeypatch.setattr(worker_loop, "report_readiness_loop", fake_loop)
    monkeypatch.setenv("FACTORY_READINESS_INTERVAL_SECONDS", "45")

    await worker_loop._readiness_task("w-7", source="the-source")

    assert seen == {"interval_s": 45.0, "source": "the-source", "worker_id": "w-7"}
