"""F-03 against the real proxy: an allowlisted host is reachable on its web ports and nowhere else.

The regex tests in test_egress_proxy.py cannot show how tinyproxy applies FilterURLs to a CONNECT
request, which is the path a sandbox uses to reach Postgres or Studio on an allowlisted host.
Skipped only when no Docker daemon is available.
"""
from __future__ import annotations

import shutil
import socket
import subprocess
import time
import uuid
from pathlib import Path

import pytest

from factory.sandbox.egress_proxy import render_allowlist

REPO = Path(__file__).resolve().parents[3]
TARGET_HOST = "target"
LISTENING_PORTS = (443, 5432)


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], check=check, capture_output=True, text=True)


def _build_proxy_image(tag: str, tmp_path: Path) -> None:
    template = tmp_path / "infra" / "egress-proxy" / "tinyproxy.conf.template"
    template.parent.mkdir(parents=True)
    shutil.copy(REPO / "infra/egress-proxy/tinyproxy.conf.template", template)
    _docker("build", "-q", "-f", str(REPO / "factory/docker/Dockerfile.egress-proxy"), "-t", tag, str(tmp_path))


def _published_port(container: str) -> int:
    out = _docker("port", container, "8888").stdout.splitlines()[0]
    return int(out.rsplit(":", 1)[1])


def _connect_status(proxy_port: int, authority: str) -> int:
    for _ in range(40):
        try:
            with socket.create_connection(("127.0.0.1", proxy_port), timeout=5) as sock:
                sock.sendall(f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n".encode())
                return int(sock.recv(256).split()[1])
        except (ConnectionError, IndexError, socket.timeout):
            time.sleep(0.25)
    raise AssertionError("the egress proxy never answered")


def _skip_without_docker() -> None:
    if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        pytest.skip("no Docker daemon")


def _start_stack(suffix: str, tag: str, net: str, allowlist) -> str:
    """Start the allowlisted target and the proxy on one private network; returns the proxy container name."""
    proxy = f"egress-proxy-{suffix}"
    _docker("network", "create", net)
    listeners = " & ".join(f"nc -lk -p {p}" for p in LISTENING_PORTS)
    _docker("run", "-d", "--name", f"t-{suffix}", "--network", net, "--network-alias", TARGET_HOST,
            "alpine:3.20", "sh", "-c", f"{listeners} & wait")
    _docker("run", "-d", "--name", proxy, "--network", net, "-p", "127.0.0.1::8888",
            "-v", f"{allowlist}:/etc/tinyproxy/allowlist:ro", tag)
    return proxy


def _remove_stack(suffix: str, tag: str, net: str) -> None:
    for name in (f"egress-proxy-{suffix}", f"t-{suffix}"):
        _docker("rm", "-f", name, check=False)
    _docker("network", "rm", net, check=False)
    _docker("rmi", "-f", tag, check=False)


@pytest.fixture(scope="module")
def proxy_port(tmp_path_factory):
    _skip_without_docker()
    suffix = uuid.uuid4().hex[:8]
    tag, net = f"egress-proxy-test:{suffix}", f"egress-net-{suffix}"
    allowlist = tmp_path_factory.mktemp("proxy") / "allowlist"
    allowlist.write_text(render_allowlist([TARGET_HOST]))
    _build_proxy_image(tag, tmp_path_factory.mktemp("ctx"))
    try:
        yield _published_port(_start_stack(suffix, tag, net, allowlist))
    finally:
        _remove_stack(suffix, tag, net)


def test_connect_to_an_allowlisted_host_on_a_non_web_port_is_refused(proxy_port):
    assert _connect_status(proxy_port, f"{TARGET_HOST}:5432") == 403


def test_connect_to_an_allowlisted_host_on_the_tls_port_is_allowed(proxy_port):
    assert _connect_status(proxy_port, f"{TARGET_HOST}:443") == 200


def test_connect_to_a_host_off_the_allowlist_is_refused(proxy_port):
    assert _connect_status(proxy_port, "other.example:443") == 403
