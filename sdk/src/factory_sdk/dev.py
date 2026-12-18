"""factory dev — boot the compose stack reliably.

Public surface:
    cmd_dev(...)          ← invoked by CLI
    service_health_states(...)   ← parses `docker compose ps`
    wait_until_healthy(...)      ← polls service_health_states
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Mapping

from factory_sdk.doctor import ProbeStatus, run_all_probes
from factory_sdk.sandbox_build import build_missing_sandbox_images
from factory_sdk.setup_probes import SANDBOX_IMAGES_PROBE, probe_agent_models


def service_health_states(
    run_cmd: Callable[..., Any] = subprocess.run,
) -> dict[str, str]:
    """Returns {service_name: state} for every service in the project.

    For services with a healthcheck, state is the Health field
    ('healthy', 'unhealthy', 'starting'). For services without one, the State
    field ('running', 'exited') is used so callers can still tell if a
    healthcheck-less service is alive.

    Returns an empty dict on any compose error (no project, daemon down) —
    callers retry until the dict is non-empty.
    """
    proc = run_cmd(
        ["docker", "compose", "ps", "--format", "json", "--all"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        return {}
    out: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        name = row.get("Service") or ""
        if not name:
            continue
        out[name] = row.get("Health") or row.get("State") or "unknown"
    return out


@dataclass(frozen=True)
class WaitResult:
    ok: bool
    lagging: set[str]


_OK_STATES = frozenset({"healthy", "running"})


def wait_until_healthy(
    required: set[str],
    states_provider: Callable[[], dict[str, str]] = service_health_states,
    sleep: Callable[[float], None] = time.sleep,
    timeout_seconds: int = 180,
    poll_interval: float = 2.0,
) -> WaitResult:
    """Polls states_provider until every service in `required` is healthy/running.

    Returns WaitResult(ok=True, lagging=set()) on success.
    Returns WaitResult(ok=False, lagging=<not-yet-ok>) if timeout_seconds elapses
    before every required service becomes ok.
    """
    deadline = time.monotonic() + timeout_seconds
    while True:
        states = states_provider()
        lagging = {s for s in required if states.get(s) not in _OK_STATES}
        if not lagging:
            return WaitResult(ok=True, lagging=set())
        if time.monotonic() >= deadline:
            return WaitResult(ok=False, lagging=lagging)
        sleep(poll_interval)


def dump_recent_logs(
    services: set[str],
    run_cmd: Callable[..., Any] = subprocess.run,
    lines: int = 50,
) -> None:
    """Print the last `lines` of each service's logs to stderr.

    Used to diagnose timeouts: when a service never becomes healthy, we want
    its tail visible so the dev can see why without separate compose invocations.
    """
    for svc in sorted(services):
        proc = run_cmd(
            ["docker", "compose", "logs", "--tail", str(lines), "--no-color", svc],
            capture_output=True, text=True,
        )
        sys.stderr.write(f"\n--- last {lines} lines of {svc} ---\n")
        sys.stderr.write(proc.stdout or "(no output)\n")
        if proc.stderr:
            sys.stderr.write(proc.stderr)


# Tracks the compose services we wait on; keep in sync with docker-compose.yml.
DEFAULT_REQUIRED_SERVICES = frozenset({
    "postgres",
    "redis",
    "frontend",
    "orchestrator",
    "context-service",
    "factory-worker",
})


def _run_doctor_or_fail(env: Mapping[str, str]) -> int | None:
    """Run pre-flight probes; return 1 if any fail, else None."""
    sys.stdout.write("Running pre-flight checks ...\n")
    probes = run_all_probes(env=env)
    # Missing sandbox images are what dev builds next, so they must not block it.
    failed = [p for p in probes if p.status is ProbeStatus.FAIL and p.name != SANDBOX_IMAGES_PROBE]
    if failed:
        sys.stderr.write("\nPre-flight failed:\n")
        for p in failed:
            sys.stderr.write(f"  \u2717 {p.name}: {p.detail}\n")
            sys.stderr.write(f"    \u2192 {p.remediation}\n")
        return 1
    deferred = [p for p in probes if p.status is ProbeStatus.DEFER]
    for p in (p for p in probes if p.status is ProbeStatus.WARN):
        sys.stdout.write(f"  ! {p.name}: {p.detail}\n")
    for p in deferred:
        sys.stdout.write(f"  \u2026 {p.name}: {p.detail}\n")
    sys.stdout.write(f"  \u2713 {len(probes) - len(deferred)} preconditions OK\n\n")
    return None


def _compose_up_or_fail(run_cmd: Callable[..., Any]) -> int | None:
    """Launch compose stack in detached mode; return 1 on failure, else None."""
    sys.stdout.write("Booting compose stack ...\n")
    proc = run_cmd(["docker", "compose", "up", "-d"], capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(f"`docker compose up -d` failed:\n{proc.stderr}\n")
        return 1
    return None


def _wait_or_dump_logs(required: set[str], run_cmd: Callable[..., Any]) -> int | None:
    """Wait for all required services to become healthy; dump logs and return 1 on timeout."""
    sys.stdout.write("Waiting for services to become healthy ...\n")
    result = wait_until_healthy(required=required)
    if not result.ok:
        sys.stderr.write(
            f"\nServices did not become healthy in time: {sorted(result.lagging)}\n"
        )
        dump_recent_logs(services=result.lagging, run_cmd=run_cmd)
        return 1
    return None


def _hint_if_agents_lack_models(env: Mapping[str, str]) -> None:
    """The registry is only reachable now, so this is the first moment the check can run."""
    result = probe_agent_models(env)
    if result.status is ProbeStatus.FAIL:
        sys.stdout.write(f"\n  ! {result.detail}\n    -> {result.remediation}\n")


def _print_stack_urls(env: Mapping[str, str]) -> None:
    """Print the local access URLs for the running stack (the UI port follows FACTORY_UI_PORT)."""
    ui = f"http://localhost:{env.get('FACTORY_UI_PORT') or '3000'}"
    sys.stdout.write("\n\u2713 Stack up.\n")
    sys.stdout.write("  Orchestrator API: http://localhost:5085\n")
    sys.stdout.write(f"  Frontend:         {ui}\n")
    sys.stdout.write(f"  Open:             {ui}/studio\n")


def cmd_dev(
    required_services: set[str] | None = None,
    run_cmd: Callable[..., Any] = subprocess.run,
    env: Mapping[str, str] | None = None,
) -> int:
    """Boot the dev stack: doctor → build missing sandbox images → compose up -d → wait healthchecks → print URL."""
    env = env if env is not None else dict(os.environ)
    required = required_services or set(DEFAULT_REQUIRED_SERVICES)
    if (rc := _run_doctor_or_fail(env)) is not None:
        return rc
    if (rc := build_missing_sandbox_images(env, run_cmd)) is not None:
        return rc
    if (rc := _compose_up_or_fail(run_cmd)) is not None:
        return rc
    if (rc := _wait_or_dump_logs(required, run_cmd)) is not None:
        return rc
    _print_stack_urls(env)
    _hint_if_agents_lack_models(env)
    return 0
