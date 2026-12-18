"""HTTP plumbing shared by `publish.py` and `client.py`.

Lives apart from `factory_sdk.dsl` on purpose: the DSL half must stay free of
network clients (see sdk/tests/dsl/test_no_runtime_dependencies.py).
"""

from __future__ import annotations

import httpx

_DEFAULT_TIMEOUT_SECONDS = 30.0


def open_client(
    *,
    base_url: str = "",
    headers: dict[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """`transport` is the test seam: pytest passes an `httpx.MockTransport`."""
    return httpx.Client(
        base_url=base_url,
        headers=headers or {},
        timeout=_DEFAULT_TIMEOUT_SECONDS,
        transport=transport,
    )


def error_detail(response: httpx.Response) -> str:
    """The server's own explanation, because a bare status code sends the
    operator to the service logs to learn what a response body already said.
    """
    try:
        body = response.json()
    except ValueError:
        return response.text
    if not isinstance(body, dict):
        return response.text
    return body.get("detail") or body.get("error") or response.text
