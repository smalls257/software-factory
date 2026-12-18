"""Outbound HTTPS client for the orchestrator worker-cycle lease API."""

from __future__ import annotations

import asyncio
import logging
import os

import httpx

from factory._orchestrator_auth import auth_headers

logger = logging.getLogger(__name__)


class LeaseError(RuntimeError):
    """Base error for orchestrator worker-cycle lease failures."""

    def __init__(self, error_code: str, detail: str, status_code: int) -> None:
        super().__init__(f"{error_code} ({status_code}): {detail}")
        self.error_code = error_code
        self.detail = detail
        self.status_code = status_code


class LeaseLostError(LeaseError):
    """The cycle lease expired or was reclaimed by another worker."""


class RunEndedError(LeaseError):
    """The run was cancelled or terminated while the worker held the lease."""


def orchestrator_base_url() -> str:
    """Resolve the orchestrator HTTP base URL at call time."""
    return (
        os.environ.get("ORCHESTRATOR_URL")
        or os.environ.get("FACTORY_API_URL")
        or "http://localhost:5085"
    ).rstrip("/")


class CycleApiClient:
    """Thin HTTPS adapter over WorkerCyclesController."""

    def __init__(
        self,
        base_url: str | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        self._base_url = (base_url or orchestrator_base_url()).rstrip("/")
        self._timeout_s = timeout_s
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout_s)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> CycleApiClient:
        return self

    async def __aexit__(self, *_args) -> None:
        await self.aclose()

    async def claim(self, worker_id: str) -> dict | None:
        """Claim the oldest queued cycle, or return None on 204 No Content."""
        resp = await self._post("/api/worker/cycles/claim", {"worker_id": worker_id})
        if resp.status_code == 204:
            return None
        self._raise_for_error(resp)
        return resp.json()

    async def heartbeat(self, run_id: str, cycle: int, lease_token: str) -> dict:
        """Renew the cycle lease and check whether cancellation was requested."""
        resp = await self._post(
            f"/api/worker/cycles/{run_id}/{cycle}/heartbeat",
            {"lease_token": lease_token},
        )
        self._raise_for_error(resp)
        return resp.json()

    async def checkpoint(self, run_id: str, cycle: int, payload: dict) -> dict:
        """Persist a finished node's step record and cursor advance."""
        resp = await self._post(f"/api/worker/cycles/{run_id}/{cycle}/checkpoint", payload)
        self._raise_for_error(resp)
        return resp.json()

    async def suspend_gate(self, run_id: str, cycle: int, payload: dict) -> None:
        """Park the cycle at a gating node after tearing down its sandbox."""
        resp = await self._post(f"/api/worker/cycles/{run_id}/{cycle}/suspend-gate", payload)
        self._raise_for_error(resp)

    async def complete(self, run_id: str, cycle: int, payload: dict) -> dict:
        """Complete the cycle on END or unrouted failure."""
        resp = await self._post(f"/api/worker/cycles/{run_id}/{cycle}/complete", payload)
        self._raise_for_error(resp)
        return resp.json()

    async def report_readiness(self, body: dict) -> None:
        """Publish the secret names this worker holds. Raises httpx.HTTPStatusError on non-2xx."""
        resp = await self._client.put(
            f"{self._base_url}/api/worker/readiness", json=body, headers=auth_headers(),
        )
        resp.raise_for_status()

    async def _post(self, path: str, body: dict) -> httpx.Response:
        return await self._client.post(
            f"{self._base_url}{path}",
            json=body,
            headers=auth_headers(),
        )

    @staticmethod
    def _raise_for_error(resp: httpx.Response) -> None:
        if resp.is_success:
            return
        code, detail = _parse_worker_error(resp)
        if code == "run_ended":
            raise RunEndedError(code, detail, resp.status_code)
        if code in ("lease_lost", "cycle_not_found") or resp.status_code in (404, 409):
            raise LeaseLostError(code, detail, resp.status_code)
        resp.raise_for_status()


def _parse_worker_error(resp: httpx.Response) -> tuple[str, str]:
    try:
        data = resp.json()
        if isinstance(data, dict):
            return str(data.get("error", "")), str(data.get("detail", resp.text))
    except ValueError:
        pass
    return "", resp.text


async def heartbeat_loop(
    api: CycleApiClient,
    run_id: str,
    cycle: int,
    lease_token: str,
    interval_s: float,
    walk_task: asyncio.Task,
) -> None:
    """Renew lease periodically and cancel walk_task if cancelled or lease lost."""
    while not walk_task.done():
        await asyncio.sleep(interval_s)
        if walk_task.done():
            return
        try:
            renewal = await api.heartbeat(run_id, cycle, lease_token)
        except LeaseError as exc:
            logger.warning("Lease lost during heartbeat (%s); cancelling cycle", exc)
            walk_task.cancel()
            return
        if renewal.get("cancel_requested"):
            logger.info("Cancellation requested by orchestrator for run %s cycle %s", run_id, cycle)
            walk_task.cancel()
            return
