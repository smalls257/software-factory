"""The default machine-only list must hold at least the routes no Studio screen calls (F-02 ruling)."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.trustedhost import TrustedHostMiddleware

from src.security.api_key import MACHINE_ONLY_PREFIXES, ApiKeyAuthMiddleware

KEY = "s3cret"


def _service_with_default_gate() -> TestClient:
    app = FastAPI()
    app.add_middleware(ApiKeyAuthMiddleware, expected_key=KEY)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost"])
    app.add_api_route("/extract", lambda: {"ok": True}, methods=["POST"])
    return TestClient(app, base_url="http://localhost:8090", client=("127.0.0.1", 50000))


def test_memory_extraction_is_machine_only_by_default():
    assert "/extract" in MACHINE_ONLY_PREFIXES


def test_a_studio_browser_cannot_trigger_memory_extraction():
    res = _service_with_default_gate().post("/extract", headers={"Origin": "http://localhost:3000"})
    assert res.status_code == 403


def test_the_machine_key_still_reaches_memory_extraction():
    assert _service_with_default_gate().post("/extract", headers={"X-Api-Key": KEY}).status_code == 200
