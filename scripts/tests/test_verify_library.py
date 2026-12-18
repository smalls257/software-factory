import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_library  # noqa: E402

MANIFESTS = [{"name": "open_pull_request", "version": 1}, {"name": "commit_and_push", "version": 1}]
LOOPS = [{"name": "build_feature", "namespace": "local"}, {"name": "deliver_feature", "namespace": "local"}]
PARAMS = {
    "build_feature": [],
    "deliver_feature": [
        {"name": "stack", "default": "dotnet"},
        {"name": "build_loop", "default": "build_feature@1"},
        {"name": "target", "default": None},
    ],
}


def _api(health="ok", versions=None, loops=LOOPS, pin_status=None, seen_pins=None):
    versions = versions or {}
    pin_status = pin_status or {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/health/library":
            return httpx.Response(200, json={"status": health})
        if path.startswith("/api/catalog/nodes/"):
            name = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"name": name, "version": versions.get(name, 1), "is_active": True})
        if path == "/loops":
            return httpx.Response(200, json=loops)
        if path.startswith("/loops/"):
            name = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"name": name, "version": 1, "params": PARAMS[name]})
        body = json.loads(request.content)
        if seen_pins is not None:
            seen_pins.append(body)
        name = body["loop"].split("@")[0]
        return httpx.Response(pin_status.get(name, 200), json={"detail": "x"})

    return httpx.Client(base_url="http://stub", transport=httpx.MockTransport(handler))


def test_healthy_library_has_no_failures():
    assert verify_library.verify(_api(), MANIFESTS) == []


def test_wrong_action_version_names_the_action():
    failures = verify_library.verify(_api(versions={"open_pull_request": 3}), MANIFESTS)
    assert len(failures) == 1 and "open_pull_request" in failures[0] and "v3" in failures[0]


def test_unresolvable_loop_names_the_loop():
    failures = verify_library.verify(_api(pin_status={"deliver_feature": 422}), MANIFESTS)
    assert len(failures) == 1 and "deliver_feature" in failures[0]


def test_empty_loop_list_fails():
    failures = verify_library.verify(_api(loops=[]), MANIFESTS)
    assert any("no loops" in f for f in failures)


def test_degraded_health_fails():
    failures = verify_library.verify(_api(health="degraded"), MANIFESTS)
    assert any("degraded" in f for f in failures)


def test_only_slots_without_a_default_are_bound():
    seen: list[dict] = []
    verify_library.verify(_api(seen_pins=seen), MANIFESTS)
    deliver = next(body for body in seen if body["loop"].startswith("deliver_feature"))
    assert deliver["params"] == {"target": "verify"}


def test_a_refused_loop_listing_is_not_reported_as_an_empty_library():
    refuse = httpx.MockTransport(lambda request: httpx.Response(401, json={"status": None}))
    failures = verify_library.verify(httpx.Client(base_url="http://stub", transport=refuse), [])
    assert "GET /loops returned HTTP 401" in failures
