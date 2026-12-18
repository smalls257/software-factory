"""Publish a Loop definition to context-service.

This is the only module in the Loop DSL's publish path where HTTP appears —
`dsl/loop.py` stays dependency-light so it produces dicts that are portable
and testable without a network.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

from factory_sdk.result import Err, Ok, Result
from factory_sdk.wire import error_detail, open_client

# /loops sits behind context-service's default-deny X-Api-Key middleware (every route
# except health requires the key -- see context-service/src/security/api_key.py), so a
# publish call without this header does not fail loud, it 401s in a way that looks like
# a routing bug rather than a missing credential. Same header name the orchestrator's
# ContextServiceApiKeyHandler and every other authenticated caller already use.
_API_KEY_ENV_VAR = "CONTEXT_SERVICE_API_KEY"


@dataclass(frozen=True)
class PublishRejected:
    status_code: int
    detail: str

    def __str__(self) -> str:
        return f"publish rejected ({self.status_code}): {self.detail}"


def publish_loop(
    definition: dict, base_url: str, *, transport: httpx.BaseTransport | None = None
) -> Result[dict, PublishRejected]:
    """POST a Loop definition dict (as produced by `@loop(...).to_dict()`) to
    context-service. Republishing identical content is a no-op server-side;
    changed content lands as a new version. A non-2xx answer is an Err, never
    a success-shaped value — a failed publish must not look like a published one.
    """
    api_key = os.environ.get(_API_KEY_ENV_VAR)
    headers = {"X-Api-Key": api_key} if api_key else {}
    with open_client(base_url=base_url, headers=headers, transport=transport) as client:
        response = client.post("/loops", json=definition)
    if response.is_success:
        return Ok(response.json())
    return Err(PublishRejected(response.status_code, error_detail(response)))
