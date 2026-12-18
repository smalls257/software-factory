"""Pre-merge deploy smoke: build the repo's container, run it, probe /health.

A green `dotnet build` + passing tests does NOT prove the app RUNS — the deployed
container can still 500 on a fresh database (no migration) or fail to serve at all.
This is the Sensor against that Paper Tiger (green CI, dead deploy): it builds the
exact Dockerfile that ships, starts it, and probes the health endpoint BEFORE the PR
merges. A failure routes back to the coder as a gate failure, so a non-viewable app
is revised instead of merged.

Runs worker-side (the agent sandbox has no docker). It builds from the sandbox's
bind-mount host path — obtained via `docker inspect`, the one path the host daemon
can actually see — so it needs no host-path plumbing through FactoryState.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Default ON — the whole point is to make deploys airtight. Set FACTORY_DEPLOY_SMOKE=0
# to disable (e.g. CI without a docker daemon). Guarded further by Dockerfile presence
# and docker availability so non-deployable contexts skip loudly rather than break.
_ENABLED = os.getenv("FACTORY_DEPLOY_SMOKE", "1") == "1"
_PROBE_PATH = os.getenv("FACTORY_DEPLOY_SMOKE_PATH", "/health")
_PROBE_HOST = os.getenv("FACTORY_DEPLOY_SMOKE_HOST", "host.docker.internal")
_HOST_PORT_BASE = int(os.getenv("FACTORY_DEPLOY_SMOKE_PORT", "18091"))
_HOST_PORT_SPAN = 100  # spread concurrent smokes across a port range to avoid clashes
_CONTAINER_PORT = int(os.getenv("FACTORY_DEPLOY_SMOKE_CONTAINER_PORT", "8080"))
_BUILD_TIMEOUT = int(os.getenv("FACTORY_DEPLOY_SMOKE_BUILD_TIMEOUT", "600"))
_PROBE_TIMEOUT = int(os.getenv("FACTORY_DEPLOY_SMOKE_TIMEOUT", "90"))


@dataclass(frozen=True)
class SmokeOutcome:
    """Result of a smoke attempt. skipped=True means it did not run (not a failure)."""
    ok: bool
    detail: str
    skipped: bool = False


def should_run_smoke(*, container_id: str | None, dockerfile_present: bool, docker_available: bool) -> SmokeOutcome | None:
    """Decide whether to run. Returns a 'skipped' SmokeOutcome to bypass, or None to proceed.

    Skips (loudly, never silently) when disabled, when the repo ships no Dockerfile,
    when there is no sandbox to read the build context from, or when no docker daemon
    is reachable. A skip is explicitly NOT a pass-or-fail — the caller leaves the gate
    verdict untouched.
    """
    if not _ENABLED:
        return SmokeOutcome(ok=True, detail="deploy smoke disabled (FACTORY_DEPLOY_SMOKE=0)", skipped=True)
    if not dockerfile_present:
        return SmokeOutcome(ok=True, detail="no Dockerfile in repo — nothing to smoke", skipped=True)
    if not container_id:
        return SmokeOutcome(ok=True, detail="no sandbox container — cannot resolve build context", skipped=True)
    if not docker_available:
        logger.warning("deploy smoke skipped: no docker daemon reachable from the worker")
        return SmokeOutcome(ok=True, detail="docker daemon unavailable — smoke skipped", skipped=True)
    return None


def evaluate_probe(status_code: int | None) -> SmokeOutcome:
    """A reachable health endpoint returning 2xx is a pass; anything else fails."""
    if status_code is not None and 200 <= status_code < 300:
        return SmokeOutcome(ok=True, detail=f"health probe returned {status_code}")
    if status_code is None:
        return SmokeOutcome(ok=False, detail="health probe never returned 2xx (container not serving)")
    return SmokeOutcome(ok=False, detail=f"health probe returned {status_code}, expected 2xx")


def _host_port_for(run_id: str) -> int:
    """Process-stable per-run host port so two concurrent smokes don't fight over one.
    Uses a stable hash (not the builtin, which is PYTHONHASHSEED-salted per process and
    would hand the same run_id different ports across workers/restarts)."""
    digest = hashlib.sha1(run_id.encode("utf-8")).hexdigest()
    return _HOST_PORT_BASE + (int(digest, 16) % _HOST_PORT_SPAN)


def _docker_available() -> bool:
    try:
        return subprocess.run(["docker", "version"], capture_output=True, timeout=15).returncode == 0
    except Exception:
        return False


def _build_context_path(container_id: str) -> str | None:
    """The host path of the sandbox's repo bind-mount — the only path the host docker
    daemon can read as a build context (the worker's own filesystem is invisible to it)."""
    result = subprocess.run(
        ["docker", "inspect", "--format", "{{json .Mounts}}", container_id],
        capture_output=True, text=True, timeout=15,
    )
    if result.returncode != 0:
        return None
    for mount in json.loads(result.stdout or "[]"):
        if mount.get("Destination", "").endswith("/repo"):
            return mount.get("Source")
    return None


def _poll_health(url: str, timeout_s: int) -> int | None:
    """Poll until a 2xx (or any HTTP status) is seen, or the timeout elapses.
    Returns the last status code seen, or None if the server never responded."""
    deadline = time.monotonic() + timeout_s
    last: int | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            last = exc.code  # server responded (e.g. 404/500) — record and keep polling for 2xx
        except Exception:
            pass  # connection refused / not up yet — keep waiting
        time.sleep(3)
    return last


def _smoke_run_cmd(name: str, host_port: int, tag: str) -> list[str]:
    return ["docker", "run", "-d", "--name", name, "-p", f"{host_port}:{_CONTAINER_PORT}", tag]


def run_deploy_smoke(*, workspace: str, container_id: str | None, run_id: str, dockerfile_present: bool) -> SmokeOutcome:
    """Build the repo image, run it, probe health, and always clean up. Worker-side."""
    decision = should_run_smoke(
        container_id=container_id,
        dockerfile_present=dockerfile_present,
        docker_available=_docker_available(),
    )
    if decision is not None:
        logger.info("deploy smoke: %s", decision.detail)
        return decision

    context = _build_context_path(container_id)  # type: ignore[arg-type]
    if not context:
        logger.warning("deploy smoke skipped: could not resolve sandbox build context")
        return SmokeOutcome(ok=True, detail="build context unresolved — smoke skipped", skipped=True)

    tag = f"factory-smoke-{run_id}".lower()
    name = tag
    host_port = _host_port_for(run_id)
    try:
        build = subprocess.run(
            ["docker", "build", "-t", tag, context],
            capture_output=True, text=True, timeout=_BUILD_TIMEOUT,
        )
        if build.returncode != 0:
            return SmokeOutcome(ok=False, detail=f"docker build failed: {(build.stderr or build.stdout)[-500:]}")

        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        run = subprocess.run(_smoke_run_cmd(name, host_port, tag), capture_output=True, text=True, timeout=60)
        if run.returncode != 0:
            return SmokeOutcome(ok=False, detail=f"docker run failed: {(run.stderr or run.stdout)[-500:]}")

        status = _poll_health(f"http://{_PROBE_HOST}:{host_port}{_PROBE_PATH}", _PROBE_TIMEOUT)
        outcome = evaluate_probe(status)
        if not outcome.ok:
            crash = subprocess.run(["docker", "logs", "--tail", "30", name], capture_output=True, text=True)
            return SmokeOutcome(ok=False, detail=f"{outcome.detail}. container logs:\n{(crash.stdout + crash.stderr)[-600:]}")
        return outcome
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)
