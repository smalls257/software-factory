import json

import httpx

from factory_sdk.publish import PublishRejected, publish_loop
from factory_sdk.result import Err, Ok


def _transport(handler):
    return httpx.MockTransport(handler)


def test_publish_posts_the_definition_to_loops_and_returns_the_body():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"name": "demo", "version": 3, "id": "lv-1"})

    result = publish_loop({"name": "demo"}, "http://cs", transport=_transport(handler))

    assert result == Ok({"name": "demo", "version": 3, "id": "lv-1"})
    assert seen == {"path": "/loops", "body": {"name": "demo"}}


def test_publish_sends_the_api_key_when_configured(monkeypatch):
    monkeypatch.setenv("CONTEXT_SERVICE_API_KEY", "secret")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers.get("X-Api-Key")
        return httpx.Response(200, json={})

    publish_loop({}, "http://cs", transport=_transport(handler))

    assert seen["key"] == "secret"


def test_a_rejected_publish_is_an_err_carrying_the_server_detail():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"detail": "unknown agent coder@9"})

    result = publish_loop({}, "http://cs", transport=_transport(handler))

    assert result == Err(PublishRejected(422, "unknown agent coder@9"))
