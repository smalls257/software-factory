"""F-23: worker probes cannot be aimed at metadata, loopback or private addresses unless the operator allows the host."""
from __future__ import annotations

import asyncio
import http.server
import threading

import httpx
import pytest

from factory.catalog_nodes._probe_target import PinnedTransport, ProbeAllowed, ProbeRefused, check_probe_url

_NONE: frozenset[str] = frozenset()


def _resolves_to(*addresses: str):
    return lambda _host: list(addresses)


@pytest.mark.parametrize("url", [
    "http://169.254.169.254/latest/meta-data",
    "http://127.0.0.1:5432",
    "http://10.0.0.5:6379",
    "http://[::1]:8090",
    "http://[fe80::1]/",
    "ftp://example.org/",
    "file:///etc/passwd",
])
def test_literal_internal_addresses_and_non_http_schemes_are_refused(url):
    assert isinstance(check_probe_url(url, _NONE), ProbeRefused)


def test_a_name_resolving_to_an_internal_address_is_refused():
    verdict = check_probe_url("http://rebind.example/", _NONE, _resolves_to("93.184.216.34", "10.1.2.3"))
    assert isinstance(verdict, ProbeRefused)


def test_a_public_address_is_allowed():
    assert check_probe_url("https://example.org/", _NONE, _resolves_to("93.184.216.34")) == ProbeAllowed()


def test_operator_allowlist_permits_a_private_host_but_never_metadata():
    allowed = frozenset({"langfuse", "169.254.169.254"})
    assert check_probe_url("http://langfuse:3000", allowed, _resolves_to("172.18.0.9")) == ProbeAllowed()
    assert isinstance(check_probe_url("http://169.254.169.254/", allowed), ProbeRefused)


@pytest.mark.parametrize("url", ["http://100.100.100.200/latest", "http://198.18.0.1/"])
def test_non_global_ranges_beyond_private_are_refused(url):
    # 100.64.0.0/10 (carrier-grade NAT, where some clouds put metadata) is neither private nor reserved by name.
    assert isinstance(check_probe_url(url, _NONE), ProbeRefused)


def test_an_allowed_verdict_names_the_address_that_was_checked():
    verdict = check_probe_url("https://example.org/", _NONE, _resolves_to("93.184.216.34"))
    assert verdict.addresses == ("93.184.216.34",)


def test_the_connection_goes_to_the_checked_address_not_a_second_lookup():
    # The host does not resolve anywhere; reaching the local server proves the pinned address was used.
    server = http.server.HTTPServer(("127.0.0.1", 0), _Echo)
    threading.Thread(target=server.handle_request, daemon=True).start()

    async def fetch() -> str:
        async with httpx.AsyncClient(transport=PinnedTransport("rebind.invalid", "127.0.0.1")) as client:
            return (await client.get(f"http://rebind.invalid:{server.server_port}/")).text

    try:
        assert asyncio.run(fetch()) == "rebind.invalid"
    finally:
        server.server_close()


def test_a_request_to_another_host_is_refused_by_the_pin():
    async def fetch():
        async with httpx.AsyncClient(transport=PinnedTransport("checked.invalid", "127.0.0.1")) as client:
            await client.get("http://other.invalid/")

    with pytest.raises(httpx.ConnectError):
        asyncio.run(fetch())


class _Echo(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        body = self.headers["Host"].split(":")[0].encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass
