"""Decides whether a loop-supplied URL may be probed from the worker (F-23). Mirrors context-service/src/probe_target_policy.py: the two ship as separate images and cannot share code.

A probe records the status or error it got, so an unchecked target makes the worker a port scanner
for the internal network and the cloud metadata endpoint.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

ALLOWED_HOSTS_ENV = "FACTORY_PROBE_ALLOWED_HOSTS"
Resolver = Callable[[str], list[str]]


@dataclass(frozen=True)
class ProbeAllowed:
    # The addresses the host resolved to when it was checked; compare=False so a verdict still equals a bare allow.
    addresses: tuple[str, ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class ProbeRefused:
    reason: str


def operator_allowed_hosts() -> frozenset[str]:
    raw = os.environ.get(ALLOWED_HOSTS_ENV, "")
    return frozenset(h.strip().lower() for h in raw.split(",") if h.strip())


def resolve_host(host: str) -> list[str]:
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, None)})
    except (socket.gaierror, UnicodeError):
        # An empty answer is not "nothing to refuse": check_probe_url refuses it, because a transport that
        # resolves the name itself later could be handed a different (internal) answer than this check saw.
        return []


def check_probe_url(url: str, allowed_hosts: frozenset[str], resolver: Resolver = resolve_host) -> ProbeAllowed | ProbeRefused:
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ProbeRefused("probe URL must be http(s) with a host")
    host = parts.hostname.lower()
    addresses = [host] if _is_ip_literal(host) else resolver(host)
    if not addresses:
        return ProbeRefused(f"{host} did not resolve, so there is no checked address to connect to")
    for address in addresses:
        if (refusal := _refusal_for(address, host in allowed_hosts)) is not None:
            return ProbeRefused(f"{host} ({address}): {refusal}")
    return ProbeAllowed(addresses=tuple(addresses))


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_V4_COMPATIBLE = ipaddress.ip_network("::/96")
_SIIT_TRANSLATED = ipaddress.ip_network("::ffff:0:0:0/96")
# Deprecated site-local space; Python still reports it as global.
_SITE_LOCAL = ipaddress.ip_network("fec0::/10")
# Metadata endpoints that are not link-local: Azure's wire server is public, Alibaba's is CGNAT, AWS's IPv6 one is unique-local.
_METADATA_ADDRESSES = frozenset(ipaddress.ip_address(a) for a in ("168.63.129.16", "100.100.100.200", "fd00:ec2::254"))


def _embedded_ipv4(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> tuple[ipaddress.IPv4Address, ...]:
    """The IPv4 addresses an IPv6 literal actually reaches: mapped, 6to4, Teredo, NAT64, SIIT-translated and the retired v4-compatible form."""
    if ip.version != 6:
        return ()
    if ip.ipv4_mapped or ip.sixtofour or ip.teredo:
        return tuple(a for a in (ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())) if a)
    if ip in _NAT64 or ip in _SIIT_TRANSLATED or (ip in _V4_COMPATIBLE and int(ip) > 1):
        return (ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF),)
    return ()


def _refusal_for(address: str, operator_approved: bool) -> str | None:
    ip = ipaddress.ip_address(address)
    for inner in _embedded_ipv4(ip):
        if (refusal := _refusal_for(str(inner), operator_approved)) is not None:
            return refusal
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip in _METADATA_ADDRESSES:
        return "link-local and metadata addresses are never probed"
    # Not "is_global": CGNAT (100.64.0.0/10) and benchmarking ranges are neither private nor reserved by name.
    if (not ip.is_global or ip in _SITE_LOCAL) and not operator_approved:
        return f"private address; add the host to {ALLOWED_HOSTS_ENV} to allow it"
    return None


class PinnedTransport(httpx.AsyncBaseTransport):
    """Connects to the address that was checked, so a DNS answer that changes after the check cannot redirect the probe.

    The URL keeps its hostname for the Host header and TLS (server name and certificate), only the
    connection target is replaced. Redirects are not followed by default, so no second host appears.
    """

    def __init__(self, host: str, address: str) -> None:
        self._host, self._address = host.lower(), address
        self._inner = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host.lower() != self._host:
            raise httpx.ConnectError(f"probe was checked for {self._host}, not {request.url.host}")
        pinned = httpx.Request(
            request.method, request.url.copy_with(host=self._address), headers=request.headers,
            stream=request.stream, extensions={**request.extensions, "sni_hostname": self._host},
        )
        return await self._inner.handle_async_request(pinned)

    async def aclose(self) -> None:
        await self._inner.aclose()
