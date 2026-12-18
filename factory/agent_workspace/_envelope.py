"""Sandbox security envelope — the exact controls ported from sandbox/runtime.py.

Kept out of docker.py so the enforced isolation surface is one focused file.
Every value here is the runtime.py value; none are invented.
"""
from __future__ import annotations

import logging
import os
from urllib.parse import urlparse

from factory.sandbox.egress_proxy import (
    _validate_domain,
    render_allowlist,
    render_tinyproxy_config,
)

logger = logging.getLogger(__name__)

# runtime.py SandboxLimits.wallclock_seconds default (sandbox/runtime.py:72).
EXEC_TIMEOUT_SECONDS = 600

# runtime.py _boot_runner_container flags (sandbox/runtime.py:287-289, 279, 281).
CAP_DROP = ["ALL"]
SECURITY_OPT = ["no-new-privileges:true"]
PIDS_LIMIT = 256
TMPFS = ["/tmp:size=512m"]

# Read-only rootfs blocks build tools that write to $HOME/caches. These tmpfs
# mounts (beyond runtime.py's /tmp) keep dotnet/nextjs builds functional under
# --read-only without granting write to the real rootfs. Tune here if a build
# needs another writable path — never re-add a dropped cap to fix a write error.
#
# /home is mounted mode=1777 (sticky world-writable, like /tmp) rather than with
# a fixed uid/gid: the sandbox user is `agent` with HOME=/home/agent, but its uid
# differs across stack images (dotnet 1655, nextjs 1001), so a hardcoded uid would
# shadow /home/agent as an unwritable root-owned dir and break dotnet's first-run
# ("Access to the path '/home/agent' is denied"). mode=1777 lets any uid create
# and own its own home under the read-only rootfs. Verified: offline `dotnet new
# console && dotnet build` succeeds; nextjs (uid 1001) can write $HOME/.cache.
# One React install leaves 225 MB of npm cache here, so 256m was nearly full after the first.
BUILD_CACHE_TMPFS = ["/home:size=1g,mode=1777", "/root:size=256m"]


def kernel_envelope_block(indent: str = "    ") -> str:
    """Render the compose kernel-surface keys (cap-drop/read-only/tmpfs).

    Single-sourced from the ported runtime.py constants so the live envelope and
    the twin's values cannot drift. The pids limit is NOT here: compose v2 rejects
    a service-level `pids_limit` alongside a `deploy.resources.limits` block
    ("can't set distinct values"), so PIDS_LIMIT is emitted under
    deploy.resources.limits.pids by _write_compose_file — same container-level
    PidsLimit, compose-valid shape.
    """
    tmpfs = TMPFS + BUILD_CACHE_TMPFS
    lines = [f"{indent}cap_drop:"]
    lines += [f"{indent}  - {c}" for c in CAP_DROP]
    lines.append(f"{indent}security_opt:")
    lines += [f"{indent}  - {s}" for s in SECURITY_OPT]
    lines.append(f"{indent}read_only: true")
    lines.append(f"{indent}tmpfs:")
    lines += [f"{indent}  - {t}" for t in tmpfs]
    return "\n".join(lines)


# External bridge the sidecar uses to reach allowlisted hosts. Named, not the
# shared service net — the sidecar bridges out, the sandbox never does.
EGRESS_BRIDGE_NETWORK = "factory-egress-net"

# Provider base-url keys, in resolution order. The provider host is deployment-
# specific (never a vendor literal); it is read from run-scoped provider env.
# A URL without a port uses its scheme's port; naming only that one keeps the host's other web port closed.
_SCHEME_PORTS = {"http": 80, "https": 443}
PROVIDER_URL_KEYS = ("PI_BASE_URL", "OPENAI_BASE_URL", "OPENAI_HOST")


def sidecar_name(run_id: str) -> str:
    return f"egress-{run_id}"


def proxy_env(run_id: str) -> dict[str, str]:
    url = f"http://{sidecar_name(run_id)}:8888"
    return {"HTTP_PROXY": url, "HTTPS_PROXY": url, "http_proxy": url, "https_proxy": url}


def provider_egress_host(provider_env: dict[str, str]) -> str | None:
    """Provider allowlist entry (`host` or `host:port`) from run-scoped provider env, or None if unset.

    None means "no provider URL configured" — a legitimate, silent case; the
    allowlist simply gets no provider addition. A URL that IS present but whose
    host is not a conforming hostname raises instead: dropping it silently would
    narrow the perimeter with no signal, and the run would fail later with an
    unexplained network error instead of a clear one at sandbox setup.
    """
    raw = next((provider_env[k] for k in PROVIDER_URL_KEYS if provider_env.get(k)), None)
    if not raw:
        return None
    return _host_with_port(raw)


def _host_with_port(raw_url: str) -> str | None:
    """The port travels with the host because the sandbox must reach the model endpoint on its exact
    port only; the provider host is often the Docker host or a LAN box whose other ports (Studio,
    Postgres, Redis) must stay unreachable (F-03)."""
    parsed = urlparse(raw_url if "://" in raw_url else f"//{raw_url}")
    _validate_domain(parsed.hostname or "")
    port = parsed.port or _SCHEME_PORTS.get(parsed.scheme)
    return f"{parsed.hostname}:{port}" if port else parsed.hostname


def build_egress_allowlist(provider_env: dict[str, str] | None) -> list[str]:
    """Run-specific additions to the sandbox egress allowlist.

    The default infra hosts (github, pypi) live in egress_proxy.DEFAULT_ALLOWLIST.
    The only run-specific addition is the provider host, derived from provider_env
    rather than written literally. Blueprint-declared egress domains are NOT a
    capability today — no blueprint metadata carries them — so nothing else is read.
    `RunIntakeBlueprintInput.Egress`
    is a *capability* list (http / fs.write / shell.exec) checked at intake against
    an allowlist of permitted capability names — it is not a hostname and must
    never reach this hostname allowlist.

    Validation lives entirely in provider_egress_host — a present-but-malformed
    host raises there. Re-checking here would be dead code: this function can
    only ever see a host that already passed that check.
    """
    host = provider_egress_host(provider_env or {})
    return [host] if host else []


def write_egress_config(run_dir: str, extra_domains: list[str]) -> str:
    """Write tinyproxy.conf + allowlist into run_dir/egress/. Returns the dir."""
    egress_dir = os.path.join(run_dir, "egress")
    os.makedirs(egress_dir, exist_ok=True)
    with open(os.path.join(egress_dir, "tinyproxy.conf"), "w") as f:
        f.write(render_tinyproxy_config(extra_domains))
    with open(os.path.join(egress_dir, "allowlist"), "w") as f:
        f.write(render_allowlist(extra_domains))
    return egress_dir
