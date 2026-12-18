"""Shared client for catalog nodes that talk to GitHub.

Issue operations go through the orchestrator's own GitHub identity. Registry
credentials come from the worker's own identity: the orchestrator no longer
hands tokens out, so the control plane holds names only.

Currently only `open_issue` consumes this; expand domain-shaped ops here as more
nodes need GitHub (PR comments, workflow dispatch, etc.).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

from factory.github_app import get_installation_token


@dataclass(frozen=True)
class IssueRef:
    number: int
    url: str


def _orchestrator_base_url(ctx: dict | None = None) -> str:
    if ctx and (url := ctx.get("orchestrator_url")):
        return str(url)
    return os.environ.get("ORCHESTRATOR_URL") \
        or os.environ.get("FACTORY_API_URL", "http://localhost:5085")


async def open_issue(
    *,
    repo: str,
    title: str,
    body: str,
    labels: list[str] | None = None,
    ctx: dict | None = None,
    timeout_seconds: float = 30.0,
) -> IssueRef:
    """Posts /api/github/{owner}/{repoName}/issues. Raises httpx.HTTPStatusError on non-2xx."""
    owner, name = repo.split("/", 1)
    base = _orchestrator_base_url(ctx).rstrip("/")
    payload = {"title": title, "body": body, "labels": labels or []}
    api_key = os.environ.get("ORCHESTRATOR_API_KEY", "")
    headers = {"X-Api-Key": api_key} if api_key else {}
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        resp = await client.post(
            f"{base}/api/github/{owner}/{name}/issues", json=payload, headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()
    return IssueRef(number=int(data["number"]), url=str(data["url"]))


@dataclass(frozen=True)
class RegistryCredential:
    username: str
    token: str


def registry_credential() -> RegistryCredential:
    return RegistryCredential(username="x-access-token", token=get_installation_token())


async def fetch_registry_token(
    *,
    ctx: dict | None = None,
    timeout_seconds: float = 30.0,
) -> RegistryCredential:
    """Kept under its old name for callers that inject it (runtime_artifacts); ctx and timeout are unused
    because no network call is made any more."""
    return registry_credential()
