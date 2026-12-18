"""Hermetic tests for the context-service caller-identity seam (machine vs operator).

No DB, no network: the gate is a pure request filter, so a stub app is enough.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.trustedhost import TrustedHostMiddleware

from src.security.api_key import ApiKeyAuthMiddleware

KEY = "s3cret"
STUDIO = "http://localhost:3000"


def _stub_app() -> FastAPI:
    app = FastAPI()

    @app.api_route("/api/sources", methods=["GET", "POST"])
    def _sources():
        return {"ok": True}

    @app.api_route("/internal/pins", methods=["GET", "POST"])
    def _internal():
        return {"ok": True}

    return app


def _client(peer: str = "127.0.0.1", **gate) -> TestClient:
    app = _stub_app()
    # The stub names its own machine-only prefix: the service has none by default (see api_key.py).
    gate.setdefault("machine_only_prefixes", ("/internal",))
    app.add_middleware(ApiKeyAuthMiddleware, expected_key=KEY, **gate)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "context-service"])
    return TestClient(app, base_url="http://localhost:8090", client=(peer, 50000))


def test_machine_key_is_admitted_from_any_peer_without_origin():
    client = _client(peer="203.0.113.7")
    assert client.post("/api/sources", headers={"X-Api-Key": KEY}).status_code == 200


def test_machine_key_reaches_machine_only_routes():
    assert _client().get("/internal/pins", headers={"X-Api-Key": KEY}).status_code == 200


def test_operator_on_loopback_with_studio_origin_is_admitted():
    assert _client().post("/api/sources", headers={"Origin": STUDIO}).status_code == 200


def test_operator_is_refused_on_machine_only_routes():
    assert _client().get("/internal/pins", headers={"Origin": STUDIO}).status_code == 403


def test_operator_is_refused_on_machine_only_subpaths():
    assert _client().post("/internal/pins/9", headers={"Origin": STUDIO}).status_code == 403


def test_foreign_origin_post_is_refused():
    res = _client().post("/api/sources", headers={"Origin": "http://evil.example"})
    assert res.status_code == 401


def test_post_without_origin_or_referer_is_refused():
    assert _client().post("/api/sources").status_code == 401


def test_post_with_studio_referer_is_admitted():
    res = _client().post("/api/sources", headers={"Referer": STUDIO + "/studio"})
    assert res.status_code == 200


def test_get_without_origin_is_admitted_for_the_operator():
    assert _client().get("/api/sources").status_code == 200


def test_websocket_style_upgrade_without_origin_is_refused():
    res = _client().get("/api/sources", headers={"Upgrade": "websocket", "Connection": "Upgrade"})
    assert res.status_code == 401


def test_lan_peer_is_refused_even_with_studio_origin():
    res = _client(peer="192.168.1.50").get("/api/sources", headers={"Origin": STUDIO})
    assert res.status_code == 401


def test_configured_network_makes_a_compose_peer_the_operator():
    client = _client(peer="172.19.0.4", operator_networks=("127.0.0.0/8", "172.16.0.0/12"))
    assert client.get("/api/sources", headers={"Origin": STUDIO}).status_code == 200


def test_wrong_key_from_loopback_is_not_downgraded_to_operator():
    res = _client().get("/api/sources", headers={"X-Api-Key": "nope", "Origin": STUDIO})
    assert res.status_code == 401


def test_rebinding_host_is_refused_before_auth():
    client = _client()
    res = client.get("/api/sources", headers={"Host": "rebind.evil.example", "X-Api-Key": KEY})
    assert res.status_code == 400


def test_compose_service_name_host_is_accepted():
    client = _client()
    res = client.get("/api/sources", headers={"Host": "context-service:8090", "X-Api-Key": KEY})
    assert res.status_code == 200


def test_cors_preflight_is_not_answered_permissively():
    res = _client().options(
        "/api/sources",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in res.headers


@pytest.mark.parametrize("path", ["/health", "/docs", "/openapi.json"])
def test_liveness_and_docs_stay_public(path):
    app = FastAPI()
    app.add_middleware(ApiKeyAuthMiddleware, expected_key=KEY)
    assert TestClient(app).get(path).status_code != 401


def test_every_default_machine_only_prefix_guards_a_route_that_exists():
    # A prefix that matches no route is a protection claimed and never delivered (F-02 seam).
    from src.main import app
    from src.security.api_key import MACHINE_ONLY_PREFIXES

    # app.routes holds opaque included-router wrappers with no path; the OpenAPI schema lists every real one.
    paths = list(app.openapi()["paths"])
    assert "/pins" in paths, "route enumeration found nothing, so this guard would pass vacuously"
    vacuous = [p for p in MACHINE_ONLY_PREFIXES if not any(path == p or path.startswith(p + "/") for path in paths)]
    assert vacuous == []
