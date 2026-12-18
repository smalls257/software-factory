"""Where a provider's base_url may point, and where the bridge token may be sent (F-07).

Violation prevented: Leaky Narrative at the provider API. A caller who can repoint base_url could make
the service deliver a credential, or probe the metadata endpoint, wherever they like.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit


DEFAULT_BRIDGE_URL = "http://host.docker.internal:8099"


def provider_base_url_problem(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "base_url must be an http(s) URL with a host"
    if _is_never_reachable(parts.hostname):
        return "base_url must not point at a link-local or metadata address"
    return None


def bridge_token_for(base_url: str | None, bridge_url: str, token: str) -> str:
    """The token only for the bridge the operator configured; an empty string for anything else."""
    if not base_url or not _same_origin(base_url, bridge_url):
        return ""
    return token


def _same_origin(first: str, second: str) -> bool:
    return _origin(first) == _origin(second)


def _origin(url: str) -> tuple[str, str, int | None] | None:
    parts = urlsplit(url.strip())
    if parts.username or parts.password or not parts.hostname:
        return None
    return parts.scheme, parts.hostname.lower(), parts.port


def _is_never_reachable(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_link_local or ip.is_multicast or ip.is_unspecified
