"""pytest fixtures and configuration for the e2e test suite."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest
import requests

from .client import FactoryClient

# ── Environment config ────────────────────────────────────────────────────────

ORCHESTRATOR_URL = os.environ.get("E2E_ORCHESTRATOR_URL", "http://localhost:5085")
CONTEXT_URL = os.environ.get("E2E_CONTEXT_URL", "http://localhost:8090")
LLAMA_URL = os.environ.get("E2E_LLAMA_URL", "http://localhost:8090/llama")
WEBHOOK_SECRET = os.environ.get("E2E_WEBHOOK_SECRET", "")  # leave empty to skip sig checks
MODE = os.environ.get("E2E_MODE", "stub")

# ── Compose fixture constants ─────────────────────────────────────────────────

_COMPOSE_DIR = Path(__file__).parent / "compose"


@dataclass(frozen=True)
class ComposeEndpoints:
    ssh_host: str
    ssh_port: int
    ssh_user: str       # matches USER_NAME in compose YAML
    ssh_password: str   # matches USER_PASSWORD in compose YAML
    registry_url: str
    docker_host: str
    compose_file: Path  # absolute path to the docker-compose.yml used to start this stack


# ── Markers ───────────────────────────────────────────────────────────────────

_E2E_MARKER = re.compile(r"(?<!\w)e2e(?!\w)")
_COMPOSE_MARKER = re.compile(r"(?<!\w)compose(?!\w)")


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "live_only: requires a live agent backend (Llama or similar). Set E2E_MODE=live to run.",
    )
    config.addinivalue_line("markers", "e2e: vertical-slice end-to-end test")
    config.addinivalue_line("markers", "compose: requires factory/e2e/compose stack")


def pytest_collection_modifyitems(config, items):
    # e2e/compose markers are opt-in: skip unless caller explicitly selects them by
    # name. Word-boundary regex prevents false positives from identifiers containing
    # the marker name as a substring (e.g. some_e2e_helper).
    marker_expr = config.getoption("-m", default="") or ""
    e2e_opted_in = bool(_E2E_MARKER.search(marker_expr) or _COMPOSE_MARKER.search(marker_expr))

    if not e2e_opted_in:
        skip_e2e = pytest.mark.skip(reason="e2e — run with -m e2e to include")
        skip_compose = pytest.mark.skip(reason="compose — run with -m compose to include")
        for item in items:
            if item.get_closest_marker("e2e"):
                item.add_marker(skip_e2e)
            if item.get_closest_marker("compose"):
                item.add_marker(skip_compose)

    if MODE != "live":
        skip = pytest.mark.skip(reason="live_only — set E2E_MODE=live to run")
        for item in items:
            if item.get_closest_marker("live_only"):
                item.add_marker(skip)


# ── Session-scoped fixtures ───────────────────────────────────────────────────

@pytest.fixture(scope="session")
def orchestrator_url() -> str:
    return ORCHESTRATOR_URL


@pytest.fixture(scope="session")
def context_url() -> str:
    return CONTEXT_URL


@pytest.fixture(scope="session")
def llama_url() -> str:
    return LLAMA_URL


@pytest.fixture(scope="session")
def webhook_secret() -> str:
    return WEBHOOK_SECRET


@pytest.fixture(scope="session")
def client(orchestrator_url, context_url) -> FactoryClient:
    return FactoryClient(orchestrator_url, context_url)


# ── Test-scoped resource fixtures ─────────────────────────────────────────────

@pytest.fixture
def tmp_task(client):
    """Create a task that is automatically cancelled after the test."""
    run_id = uuid.uuid4().hex[:8]
    task = client.create_task(
        description=f"[E2E tmp task {run_id}] automated test task — safe to ignore",
        repo="example-org/e2e-test-target",
        blueprint="default",
        title=f"[E2E] tmp task {run_id}",
    )
    yield task
    client.cancel_task(task["id"])


@pytest.fixture
def tmp_project(client):
    """Create a project that is automatically deleted after the test."""
    run_id = uuid.uuid4().hex[:8]
    project = client.create_project(
        name=f"E2E Test Project {run_id}",
        description="Auto-created by e2e test suite",
    )
    yield project
    client.delete_project(project["id"])


# ── Compose stack fixture ─────────────────────────────────────────────────────

def _docker_compose_available() -> bool:
    return shutil.which("docker") is not None


def _compose_up(compose_file: Path) -> None:
    subprocess.run(
        ["docker", "compose", "-f", str(compose_file), "up", "-d"],
        check=True,
    )


def _compose_down(compose_file: Path) -> None:
    # check=False: teardown is best-effort; a cleanup error must never mask the
    # actual test failure that caused the fixture to exit.
    # -v removes named volumes so registry data does not leak between sessions.
    subprocess.run(
        ["docker", "compose", "-f", str(compose_file), "down", "-v"],
        check=False,
    )


def _endpoints(compose_file: Path) -> ComposeEndpoints:
    return ComposeEndpoints(
        ssh_host="localhost",
        ssh_port=2222,
        ssh_user="factory",
        ssh_password="factory",
        registry_url="http://localhost:5000",
        docker_host="tcp://localhost:2375",
        compose_file=compose_file,
    )


def _query_statuses(compose_file: Path) -> list[str]:
    result = subprocess.run(
        ["docker", "compose", "-f", str(compose_file), "ps", "--format", "{{.Health}}"],
        capture_output=True,
        text=True,
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _wait_for_health(compose_file: Path, timeout_s: int = 90) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        statuses = _query_statuses(compose_file)
        if any(s == "unhealthy" for s in statuses):
            raise RuntimeError(f"compose container reported unhealthy: {statuses}")
        if statuses and all(s == "healthy" for s in statuses):
            return
        time.sleep(2)
    raise TimeoutError(f"Compose stack not healthy within {timeout_s}s")


@pytest.fixture(scope="session")
def compose_stack():
    if not _docker_compose_available():
        pytest.skip("docker not available")
    compose_file = _COMPOSE_DIR / "docker-compose.yml"
    try:
        _compose_up(compose_file)
        _wait_for_health(compose_file)
        yield _endpoints(compose_file)
    finally:
        _compose_down(compose_file)


# ── GitHub API stub (open_issue e2e) ─────────────────────────────────────────────

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


@dataclass
class GithubStub:
    url: str
    received: list[dict]


@pytest.fixture(scope="session")
def github_api_stub():
    """Tiny in-process HTTP server that pretends to be api.github.com.

    Accepts POST /repos/{owner}/{repo}/issues and returns 201 with a fake
    html_url. Records every call for test inspection.
    """
    received: list[dict] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length else b"{}"
            import json as _json
            try:
                payload = _json.loads(body)
            except Exception:
                payload = {}
            received.append({"path": self.path, "body": payload})
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(_json.dumps({
                "html_url": f"https://stub.local{self.path}/1",
                "number": 1,
            }).encode())

        def log_message(self, *_args, **_kwargs) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield GithubStub(url=f"http://127.0.0.1:{port}", received=received)
    finally:
        server.shutdown()
        thread.join(timeout=5)
