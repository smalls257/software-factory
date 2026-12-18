"""Run the real Studio nginx and prove its Host and Origin gate (F-17).

502 means the request passed the gate and only the (absent) upstream failed; 403 and a dropped
connection mean the gate refused it. Skipped only when no Docker daemon is available; CI fails the job if any test here skips.
"""
import http.client
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

def _studio_image() -> str:
    # The gate runs on the image Studio ships (frontend/Dockerfile), digest and all, so a base-image
    # change that breaks the map directives is caught here rather than in a looser stand-in.
    text = (REPO / "frontend/Dockerfile").read_text()
    return re.search(r"^FROM (nginx:\S+@sha256:[0-9a-f]{64})", text, re.MULTILINE).group(1)


IMAGE = _studio_image()
PORT = 3000


def _docker_ready() -> bool:
    if shutil.which("docker") is None:
        return False
    if subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True).returncode == 0:
        return True
    return subprocess.run(["docker", "pull", "-q", IMAGE], capture_output=True).returncode == 0


def _docker(*args: str) -> None:
    subprocess.run(["docker", *args], check=True, capture_output=True)


def _start_gate(name: str, conf) -> None:
    template = (REPO / "frontend/nginx.conf.template").read_text()
    conf.write_text(template.replace("${FACTORY_EXTRA_NGINX_HOSTS}", "studio.example"))
    _docker("network", "create", name)
    _docker("run", "-d", "--name", name, "--network", name, "-p", f"127.0.0.1::{PORT}",
            "-v", f"{conf}:/etc/nginx/conf.d/default.conf:ro", IMAGE)


@pytest.fixture(scope="module")
def studio_port(tmp_path_factory):
    if not _docker_ready():
        pytest.skip("docker or the nginx image is unavailable")
    name = f"studio-gate-{uuid.uuid4().hex[:8]}"
    try:
        _start_gate(name, tmp_path_factory.mktemp("conf") / "default.conf")
        port = _published_port(name)
        _wait_until_serving(port)
        yield port
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        subprocess.run(["docker", "network", "rm", name], capture_output=True)


def _wait_until_serving(port: int) -> None:
    for _ in range(40):
        if _status(port, "GET", "/", "localhost:3000") == 200:
            return
        time.sleep(0.25)
    raise AssertionError("nginx never served the Studio root")


def _published_port(name: str) -> int:
    out = subprocess.run(["docker", "port", name, str(PORT)], check=True, capture_output=True, text=True)
    return int(out.stdout.splitlines()[0].rsplit(":", 1)[1])


def _status(port: int, method: str, path: str, host: str, headers: dict[str, str] | None = None) -> int | None:
    for _ in range(20):
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request(method, path, headers={"Host": host, **(headers or {})})
            return conn.getresponse().status
        except (http.client.RemoteDisconnected, ConnectionResetError):
            return None
        except ConnectionRefusedError:
            time.sleep(0.25)
    raise AssertionError("nginx never accepted connections")


STUDIO = "http://localhost:3000"


def test_foreign_origin_on_a_write_is_refused(studio_port):
    assert _status(studio_port, "POST", "/api/triggers/1/fire", "localhost:3000", {"Origin": "http://evil.example"}) == 403


def test_missing_origin_on_a_write_is_refused(studio_port):
    assert _status(studio_port, "POST", "/api/agent-containers/cleanup", "localhost:3000") == 403


def test_foreign_referer_without_origin_on_a_write_is_refused(studio_port):
    headers = {"Referer": "http://evil.example/page"}
    assert _status(studio_port, "POST", "/api/runs", "localhost:3000", headers) == 403


def test_websocket_upgrade_without_origin_is_refused(studio_port):
    headers = {"Upgrade": "websocket", "Connection": "Upgrade"}
    assert _status(studio_port, "GET", "/api/projects/1/terminal", "localhost:3000", headers) == 403


def test_studio_origin_write_passes_the_gate(studio_port):
    assert _status(studio_port, "POST", "/api/runs", "localhost:3000", {"Origin": STUDIO}) == 502


def test_studio_referer_write_passes_the_gate(studio_port):
    assert _status(studio_port, "POST", "/api/runs", "localhost:3000", {"Referer": STUDIO + "/x"}) == 502


def test_read_without_origin_passes_the_gate(studio_port):
    assert _status(studio_port, "GET", "/api/projects", "localhost:3000") == 502


def test_configured_hostname_is_served(studio_port):
    assert _status(studio_port, "GET", "/api/projects", "studio.example:3000") == 502


def test_rebinding_host_is_dropped(studio_port):
    assert _status(studio_port, "GET", "/api/projects", "evil.example:3000") is None


def test_bare_lan_ip_host_is_dropped(studio_port):
    assert _status(studio_port, "GET", "/", "192.168.1.20:3000") is None


def test_client_supplied_api_key_is_not_forwarded_as_authority(studio_port):
    headers = {"Origin": STUDIO, "X-Api-Key": "guess"}
    assert _status(studio_port, "POST", "/api/runs", "localhost:3000", headers) == 502
