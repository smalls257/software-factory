from __future__ import annotations
import asyncio

from factory.catalog_nodes import _github_client
from factory.catalog_nodes._github_client import fetch_registry_token, registry_credential


def test_registry_credential_uses_worker_identity(monkeypatch):
    monkeypatch.setattr(_github_client, "get_installation_token", lambda *a, **kw: "ghs_worker")

    cred = registry_credential()

    assert (cred.username, cred.token) == ("x-access-token", "ghs_worker")


def test_registry_credential_never_calls_the_orchestrator(monkeypatch):
    """The control plane holds names only; a registry credential must come from the worker's own identity."""
    monkeypatch.setattr(_github_client, "get_installation_token", lambda *a, **kw: "ghs_worker")
    monkeypatch.setattr(_github_client.httpx, "AsyncClient",
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("HTTP call made")))

    assert asyncio.run(fetch_registry_token()).token == "ghs_worker"
