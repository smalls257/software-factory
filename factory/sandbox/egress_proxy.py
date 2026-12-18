"""Per-run tinyproxy sidecar — egress allowlist rendering and domain validation.

Hostnames must be lowercase, no wildcards, no IPs, no paths — a bare RFC
952/1123 label or dot-separated label sequence (single-label forms like
`localhost`, a compose service name, or a Kubernetes short name are legitimate
deployment values, not malformations).

Allowlist composition:
    default_allowlist
      | run-specific additions (currently: the provider host)
    → allowlist file mounted into the sidecar container
"""

from __future__ import annotations

import re
from pathlib import Path

DEFAULT_ALLOWLIST = [
    "api.github.com",
    "github.com",
    "codeload.github.com",
    "pypi.org",
    "files.pythonhosted.org",
    "api.nuget.org",
    "nuget.org",
    "www.nuget.org",
    "registry.npmjs.org",
    "proxy.golang.org",
    "sum.golang.org",
]

_HOSTNAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")
_IPV4_RE = re.compile(r"^\d+\.\d+\.\d+\.\d+$")
HTTP_PORT = 80
TLS_PORT = 443
# CONNECT is the only way TLS traffic crosses the proxy; the URL filter is the primary gate and this
# list is the second lock, so a filter regex mistake still cannot open an arbitrary tunnel port.
_CONNECT_PORT_WHY = "# CONNECT tunnels are limited to the ports of allowlisted entries\n"
_TEMPLATE = Path(__file__).resolve().parents[2] / "infra" / "egress-proxy" / "tinyproxy.conf.template"


def render_tinyproxy_config(extra_domains: list[str]) -> str:
    entries = sorted(set(DEFAULT_ALLOWLIST) | set(extra_domains))
    for entry in entries:
        _validate_entry(entry)
    ports = sorted({TLS_PORT, *(p for _, p in map(parse_entry, entries) if p)})
    connect_ports = "".join(f"ConnectPort {port}\n" for port in ports)
    return _TEMPLATE.read_text() + "\n" + _CONNECT_PORT_WHY + connect_ports


def render_allowlist(extra_domains: list[str]) -> str:
    """Render one anchored regex per allowed `host` or `host:port` entry, one per line."""
    combined = sorted(set(DEFAULT_ALLOWLIST) | set(extra_domains))
    return "\n".join(_anchor(entry) for entry in combined) + "\n"


def parse_entry(entry: str) -> tuple[str, int | None]:
    """Split an allowlist entry into (host, explicit port or None)."""
    host, _, port = entry.partition(":")
    return host, int(port) if port.isdigit() else None


def _anchor(entry: str) -> str:
    """Match the URL tinyproxy sees (FilterURLs): `host:port` for CONNECT, `http://host[:port]/path` otherwise.

    A bare host allows only the web ports (80/443). Matching the host alone let an allowlisted
    host be probed on every other port: Postgres, Redis, Studio on the Docker host (F-03).
    """
    host, port = parse_entry(entry)
    ports = str(port) if port else f"{HTTP_PORT}|{TLS_PORT}"
    optional = "" if port else "?"
    return rf"^(https?://)?{re.escape(host)}(:({ports})){optional}(/|$)"


def is_valid_domain(d: str) -> bool:
    """True when `d` is a bare hostname (no wildcards/IPs/paths)."""
    return bool(_HOSTNAME_RE.match(d)) and not _IPV4_RE.match(d)


def _validate_domain(d: str) -> None:
    if not is_valid_domain(d):
        raise ValueError(
            f"egress entry '{d}' is not a bare hostname; wildcards/IPs/paths are forbidden"
        )


def _validate_entry(entry: str) -> None:
    host, port = parse_entry(entry)
    _validate_domain(host)
    if ":" in entry and (port is None or not 0 < port < 65536):
        raise ValueError(f"egress entry '{entry}' has an invalid port")
