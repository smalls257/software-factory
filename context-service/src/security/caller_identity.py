"""Who is calling the context-service: the machine, the operator, or nobody.

Mirror of the orchestrator's ICallerIdentity. Routes and middleware never read keys, peers or
headers themselves; a hosted deployment swaps `LocalCallerIdentity` for load-balancer identity
(OIDC / SSO claims) and no caller changes.
"""

from __future__ import annotations

import hmac
import ipaddress
from dataclasses import dataclass
from enum import Enum
from typing import Protocol
from urllib.parse import urlsplit

from starlette.requests import Request

KEY_HEADER = "X-Api-Key"
_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class CallerKind(Enum):
    ANONYMOUS = "anonymous"
    MACHINE = "machine"  # a service holding the internal key: the worker, the orchestrator
    OPERATOR = "operator"  # a person using Studio


class CallerIdentity(Protocol):
    def resolve(self, request: Request) -> CallerKind: ...


@dataclass(frozen=True)
class LocalCallerIdentity:
    """Key holder is the machine; a browser from a trusted network and a Studio origin is the operator."""

    machine_key: str | None
    operator_networks: tuple[str, ...] = ("127.0.0.0/8", "::1/128")
    allowed_origins: tuple[str, ...] = ("http://localhost:3000", "http://127.0.0.1:3000")

    def resolve(self, request: Request) -> CallerKind:
        if KEY_HEADER.lower() in request.headers:
            return CallerKind.MACHINE if self._key_matches(request) else CallerKind.ANONYMOUS
        trusted = self._peer_is_trusted(request) and self._origin_permits(request)
        return CallerKind.OPERATOR if trusted else CallerKind.ANONYMOUS

    def _key_matches(self, request: Request) -> bool:
        presented = request.headers.get(KEY_HEADER, "")
        if not presented or not self.machine_key:
            return False
        return hmac.compare_digest(presented, self.machine_key)

    def _peer_is_trusted(self, request: Request) -> bool:
        peer = _parse_ip(request.client.host if request.client else "")
        if peer is None:
            return False
        return any(peer in ipaddress.ip_network(net, strict=False) for net in self.operator_networks)

    def _origin_permits(self, request: Request) -> bool:
        origin = _browser_origin(request)
        if origin is not None:
            return origin in {o.rstrip("/").lower() for o in self.allowed_origins}
        # Browsers always attach an origin to a cross-site write or socket upgrade, so a missing one on
        # those means a non-browser client posing as Studio; plain reads are harmless without it.
        return request.method in _READ_METHODS and "upgrade" not in request.headers


def _parse_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    mapped = getattr(address, "ipv4_mapped", None)
    return mapped or address


def _browser_origin(request: Request) -> str | None:
    origin = request.headers.get("origin", "").rstrip("/")
    if origin:
        return origin.lower()
    parts = urlsplit(request.headers.get("referer", ""))
    return f"{parts.scheme}://{parts.netloc}".lower() if parts.scheme and parts.netloc else None
