"""Read access to the context-service registry for probes.

A probe must tell "the registry is not up" (None, so it can DEFER) from "the
registry answered no" (a Reply with a status), so the two never collapse into one.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

DEFAULT_REGISTRY_URL = "http://localhost:8090"


@dataclass(frozen=True)
class Reply:
    status: int
    body: Any


Fetch = Callable[..., "Reply | None"]


def registry_url(env: Mapping[str, str]) -> str:
    return env.get("FACTORY_CONTEXT_SERVICE_URL", DEFAULT_REGISTRY_URL).rstrip("/")


def registry_headers(env: Mapping[str, str]) -> dict[str, str]:
    api_key = env.get("CONTEXT_SERVICE_API_KEY", "")
    return {"X-Api-Key": api_key} if api_key else {}


def keyed_fetch(env: Mapping[str, str]) -> Fetch:
    """GET helper carrying the API key every context-service route requires."""
    base, headers = registry_url(env), registry_headers(env)

    def fetch(path: str, params: dict | None = None) -> Reply | None:
        try:
            resp = httpx.get(f"{base}{path}", params=params, headers=headers, timeout=3.0)
        except httpx.HTTPError:
            return None
        return Reply(resp.status_code, _json_or_text(resp))
    return fetch


def _json_or_text(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return resp.text
