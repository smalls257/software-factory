"""Doctor probes for the two things a fresh install lacks that no boot creates:
a model on each agent, and the sandbox images (built only under a compose profile).
"""
from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from factory_sdk.compose_images import ComposeUnreadable, build_profile_images, compose_file_from
from factory_sdk.loop_agents import LoopUnreadable, pinned_agents
from factory_sdk.probe_result import ProbeResult, ProbeStatus
from factory_sdk.registry import Fetch, keyed_fetch

SANDBOX_IMAGES_PROBE = "sandbox_images"
SET_MODEL_COMMAND = "factory setup-model <model>"
_DEFAULT_LOOP_PATH = "/api/platform-settings/default-loop-template"


class DockerUnavailable(Exception):
    """Docker could not answer whether an image exists."""


def missing_sandbox_images(images: Iterable[str], run_cmd: Callable[..., Any] = subprocess.run) -> list[str]:
    """Image tags absent locally. Raises DockerUnavailable when docker cannot say."""
    return [image for image in images if not _image_exists(image, run_cmd)]


def build_command(services: Iterable[str]) -> str:
    return "docker compose --profile build build " + " ".join(services)


def _image_exists(image: str, run_cmd: Callable[..., Any]) -> bool:
    try:
        proc = run_cmd(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                       capture_output=True, text=True, timeout=10)
    except FileNotFoundError as exc:
        raise DockerUnavailable("`docker` binary not on PATH") from exc
    if proc.returncode == 0:
        return True
    if "no such image" in proc.stderr.lower():
        return False
    raise DockerUnavailable(proc.stderr.strip()[:160] or f"`docker image inspect` exited {proc.returncode}")


def probe_sandbox_images(env: Mapping[str, str], run_cmd: Callable[..., Any] = subprocess.run) -> ProbeResult:
    try:
        wanted = build_profile_images(compose_file_from(env))
        missing = missing_sandbox_images(wanted, run_cmd)
    except ComposeUnreadable as exc:
        return ProbeResult(SANDBOX_IMAGES_PROBE, ProbeStatus.FAIL, str(exc), "Run from the repo root, or set FACTORY_COMPOSE_FILE.")
    except DockerUnavailable as exc:
        return ProbeResult(SANDBOX_IMAGES_PROBE, ProbeStatus.DEFER, f"could not check sandbox images: {exc}", "")
    if missing:
        return ProbeResult(SANDBOX_IMAGES_PROBE, ProbeStatus.FAIL,
                           f"sandbox images not built: {', '.join(missing)}",
                           f"{build_command(wanted[i] for i in missing)}  (`factory dev` builds them for you)")
    return ProbeResult(SANDBOX_IMAGES_PROBE, ProbeStatus.PASS, "all sandbox images present", "")


def probe_agent_models(env: Mapping[str, str], fetch: Fetch | None = None) -> ProbeResult:
    """Every active agent the default Loop pins must declare a model, or each run is refused at pin."""
    fetch = fetch or keyed_fetch(env)
    reply = fetch(_DEFAULT_LOOP_PATH)
    if reply is None or reply.status != 200:
        return _deferred("registry not reachable; agent models unchecked (expected before first `factory dev`)")
    loop_name = (reply.body or {}).get("name")
    if not loop_name:
        return _deferred("no default loop is set; agent models unchecked")
    return _check_loop_agents(fetch, loop_name)


def _deferred(detail: str) -> ProbeResult:
    return ProbeResult("agent_models", ProbeStatus.DEFER, detail, "")


def _check_loop_agents(fetch: Fetch, loop_name: str) -> ProbeResult:
    try:
        unbound = [f"{n}@{v}" for n, v in pinned_agents(fetch, loop_name) if _lacks_model(fetch, n, v)]
    except LoopUnreadable as exc:
        return ProbeResult("agent_models", ProbeStatus.FAIL, str(exc),
                           "Check the starter kit synced (context-service logs), or publish the loop.")
    if unbound:
        return ProbeResult("agent_models", ProbeStatus.FAIL,
                           f"agents with no model: {', '.join(unbound)}", SET_MODEL_COMMAND)
    return ProbeResult("agent_models", ProbeStatus.PASS,
                       f"every agent in '{loop_name}' declares a model", "")


def _lacks_model(fetch: Fetch, name: str, version: int) -> bool:
    reply = fetch(f"/agent-definitions/{name}", {"version": version})
    if reply is None or reply.status != 200:
        raise LoopUnreadable(f"agent '{name}@{version}' could not be read from the registry")
    agent = reply.body
    return agent.get("is_active", True) and not str((agent.get("model_binding") or {}).get("model") or "").strip()
