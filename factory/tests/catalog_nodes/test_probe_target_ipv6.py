"""F-23 for IPv6: a literal that wraps an internal IPv4 address is judged as that address."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from factory.catalog_nodes._probe_target import PinnedTransport, ProbeAllowed, ProbeRefused, check_probe_url

_NONE: frozenset[str] = frozenset()


@pytest.mark.parametrize("url", [
    "http://[::ffff:169.254.169.254]/",
    "http://[::ffff:127.0.0.1]:5432/",
    "http://[64:ff9b::a9fe:a9fe]/",
    "http://[64:ff9b::7f00:1]/",
    "http://[2002:a9fe:a9fe::1]/",
    "http://[::127.0.0.1]/",
    "http://[::ffff:0:a9fe:a9fe]/",
    "http://[fec0::1]/",
])
def test_an_ipv6_literal_wrapping_an_internal_ipv4_address_is_refused(url):
    # NAT64, 6to4 and v4-mapped forms reach the embedded IPv4 address, so they must be judged as that address.
    assert isinstance(check_probe_url(url, _NONE), ProbeRefused)


def test_a_public_ipv6_literal_is_allowed_and_pinned_as_checked():
    verdict = check_probe_url("http://[2606:4700:4700::1111]/", _NONE)
    assert verdict == ProbeAllowed() and verdict.addresses == ("2606:4700:4700::1111",)


def test_the_pinned_transport_connects_to_an_ipv6_address_in_brackets():
    seen = []

    class _Inner(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            seen.append(request)
            return httpx.Response(204)

    transport = PinnedTransport("v6.invalid", "2606:4700:4700::1111")
    transport._inner = _Inner()
    asyncio.run(httpx.AsyncClient(transport=transport).get("http://v6.invalid/x"))
    assert seen[0].url.host == "2606:4700:4700::1111" and "[2606:4700:4700::1111]" in str(seen[0].url)


def test_a_name_that_does_not_resolve_is_refused_because_nothing_was_checked():
    # An empty answer used to become an unpinned allow, so a second DNS answer could reach the metadata address.
    verdict = check_probe_url("http://flaky.example/", _NONE, lambda host: [])
    assert isinstance(verdict, ProbeRefused) and "did not resolve" in verdict.reason


@pytest.mark.parametrize("address", ["168.63.129.16", "100.100.100.200", "fd00:ec2::254"])
def test_cloud_metadata_addresses_beyond_link_local_are_refused_even_for_an_approved_host(address):
    # Azure's wire server is a public address, Alibaba's is CGNAT and AWS's IPv6 one is unique-local; none is link-local.
    literal = f"[{address}]" if ":" in address else address
    assert isinstance(check_probe_url(f"http://{literal}/", frozenset({address})), ProbeRefused)


def test_an_unencodable_hostname_is_a_refusal_not_a_crash():
    # getaddrinfo raises UnicodeError for a label over 63 characters; the check must answer, not propagate.
    assert isinstance(check_probe_url("http://" + "a" * 70 + ".example/", _NONE), ProbeRefused)
