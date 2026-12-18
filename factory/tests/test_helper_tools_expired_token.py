"""A helper session whose tool token lapsed says so, instead of surfacing a bare HTTP 401 (Black Box)."""
from __future__ import annotations

import httpx
import pytest

from factory.mcp_servers.helper_tools import read_tools


def _client_answering(response: httpx.Response):
    real_client = httpx.Client
    return lambda **kwargs: real_client(transport=httpx.MockTransport(lambda request: response), **kwargs)


def test_an_expired_tool_token_is_reported_as_expired_and_restartable(monkeypatch):
    refusal = httpx.Response(401, headers={"X-Auth-Failure": "tool token expired"}, json={"error": "tool token expired"})
    monkeypatch.setattr(read_tools.httpx, "Client", _client_answering(refusal))
    with pytest.raises(RuntimeError, match="tool token expired.*restart"):
        read_tools._get("/api/tasks")


def test_other_failures_keep_their_http_error(monkeypatch):
    monkeypatch.setattr(read_tools.httpx, "Client", _client_answering(httpx.Response(401)))
    with pytest.raises(httpx.HTTPStatusError):
        read_tools._get("/api/tasks")
