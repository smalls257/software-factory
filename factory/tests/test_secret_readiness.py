"""The worker reports which secret NAMES it holds so Studio can show set/missing per worker."""
from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

from factory.cycle_api_client import CycleApiClient
from factory.result import Err, Ok
from factory.secret_readiness import readiness_report, report_readiness_loop


class _StubSource:
    def __init__(self, held: dict[str, str]) -> None:
        self._held = held

    def names(self) -> frozenset[str]:
        return frozenset(self._held)

    def read(self, name: str):
        return Ok(self._held[name]) if name in self._held else Err(f"{name} missing")

    def describe(self) -> str:
        return "file,env"


@pytest.fixture
def app_env(monkeypatch):
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_AUTH_MODE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GITHUB_APP_ID", "1")
    monkeypatch.setenv("GITHUB_APP_INSTALLATION_ID", "2")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", "pem")


def test_report_lists_names_never_values(app_env):
    body = readiness_report(_StubSource({"model_api_key": "VALUE"}), "w1")

    assert body["secret_names"] == ["github_token", "model_api_key"]
    assert "VALUE" not in json.dumps(body)


def test_report_describes_the_github_identity(app_env, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "ghp_x")

    body = readiness_report(_StubSource({}), "w1")

    assert body["github"] == {"mode": "app", "identities": ["primary"], "codespaces": True}
    assert body["sources"] == ["file", "env"]
    assert body["worker_id"] == "w1"


def test_report_omits_github_token_without_a_github_identity(monkeypatch):
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_APP_ID"):
        monkeypatch.delenv(key, raising=False)

    body = readiness_report(_StubSource({"model_api_key": "v"}), "w1")

    assert body["secret_names"] == ["model_api_key"]
    assert body["github"]["identities"] == []


class _RecordingApi:
    def __init__(self, failures: int = 0) -> None:
        self.bodies: list[dict] = []
        self._failures = failures

    async def report_readiness(self, body: dict) -> None:
        self.bodies.append(body)
        if self._failures:
            self._failures -= 1
            raise httpx.HTTPStatusError("boom", request=httpx.Request("PUT", "http://o"),
                                        response=httpx.Response(500))


class _StopAfter:
    """Fake clock: records requested sleeps and cancels the loop after `ticks` of them."""
    def __init__(self, ticks: int) -> None:
        self.delays: list[float] = []
        self._ticks = ticks

    async def __call__(self, delay_s: float) -> None:
        self.delays.append(delay_s)
        if len(self.delays) >= self._ticks:
            raise asyncio.CancelledError


def _run_loop(api, sleeper, interval_s=60.0):
    async def go():
        await report_readiness_loop(
            api, interval_s, source=_StubSource({"model_api_key": "v"}), worker_id="w1", sleep=sleeper)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(go())


def test_readiness_loop_reports_at_startup_and_interval(app_env):
    api, clock = _RecordingApi(), _StopAfter(ticks=3)

    _run_loop(api, clock)

    assert len(api.bodies) == 3
    assert clock.delays == [60.0, 60.0, 60.0]


def test_readiness_failure_logs_and_continues(app_env, caplog):
    """Readiness is observability, not a run dependency: an orchestrator outage must not stop the worker."""
    api, clock = _RecordingApi(failures=1), _StopAfter(ticks=2)

    with caplog.at_level(logging.WARNING):
        _run_loop(api, clock)

    assert len(api.bodies) == 2
    assert any("500" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)


def test_client_puts_the_report_to_the_readiness_route():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    api = CycleApiClient(base_url="http://orch.test",
                         client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    asyncio.run(api.report_readiness({"worker_id": "w1"}))

    assert (seen[0].method, seen[0].url.path) == ("PUT", "/api/worker/readiness")


def test_failed_first_report_retries_with_short_backoff_then_returns_to_interval(app_env):
    """Worker may start before the orchestrator; Studio must not wait a full interval for the first report."""
    api, clock = _RecordingApi(failures=2), _StopAfter(ticks=5)

    _run_loop(api, clock)

    assert clock.delays == [2.0, 4.0, 60.0, 60.0, 60.0]


def test_retry_backoff_is_capped_at_the_interval(app_env):
    api, clock = _RecordingApi(failures=5), _StopAfter(ticks=5)

    _run_loop(api, clock, interval_s=5.0)

    assert clock.delays == [2.0, 4.0, 5.0, 5.0, 5.0]
