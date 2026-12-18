"""Gate for catalog nodes that build or run agent-written images on the worker's Docker daemon.

Violation prevented: Distributed Monolith between the sandbox envelope and the deploy path. An image
the agent wrote runs on the host daemon outside the sandbox (open egress, host access), so it needs an
operator's per-project opt-in and a compose file that cannot reach the host (F-20).
"""

from __future__ import annotations

import os
import textwrap

import yaml

from factory.catalog_nodes._compose_allowlist import service_key_violations, top_level_violations

from factory.state import FactoryState

HOST_DOCKER_PROJECTS_ENV = "FACTORY_HOST_DOCKER_PROJECTS"
_ROOT_USERS = {"", "0", "root", "0:0", "root:root"}
_ISOLATED_MODES = {"bridge", "none"}
_HOST_NAMESPACE_KEYS = ("network_mode", "pid", "ipc", "userns_mode")

HARDENED_DEFAULT_TEMPLATE = textwrap.dedent("""\
    services:
      app:
        image: {artifact_ref}
        restart: unless-stopped
        # The image is agent-written and runs on the host daemon outside the sandbox envelope.
        user: "65534:65534"
        read_only: true
        cap_drop: [ALL]
        security_opt: ["no-new-privileges:true"]
        mem_limit: 512m
        cpus: 1
        pids_limit: 256
""")


def require_project_opt_in(state: FactoryState) -> str | None:
    """None when the worker operator listed this run's project, else the reason it is refused."""
    allowed = {p.strip() for p in os.environ.get(HOST_DOCKER_PROJECTS_ENV, "").split(",") if p.strip()}
    if state.project_id and state.project_id in allowed:
        return None
    return (
        "this node builds or runs images on the worker's Docker daemon, outside the sandbox. "
        f"The worker operator must list this run's project id in {HOST_DOCKER_PROJECTS_ENV}; "
        "a Loop or run request cannot enable it for itself."
    )


def compose_violations(compose_yaml: str) -> list[str]:
    """Reasons the compose file could reach the host or run unbounded; empty when it is acceptable."""
    try:
        document = yaml.safe_load(compose_yaml) or {}
    except yaml.YAMLError as exc:
        return [f"compose file is not valid YAML: {exc}"]
    services = document.get("services") if isinstance(document, dict) else None
    if not isinstance(services, dict) or not services:
        return ["compose file declares no services"]
    per_service = [f"service '{name}': {why}" for name, svc in services.items() for why in _service_violations(svc)]
    return [*top_level_violations(document), *per_service]


def _service_violations(service: object) -> list[str]:
    if not isinstance(service, dict):
        return ["definition is not a mapping"]
    found = [*_host_access_violations(service), *_bind_mount_violations(service), *service_key_violations(service)]
    if str(service.get("user", "")).strip() in _ROOT_USERS:
        found.append("must set a non-root `user`")
    if not _has_memory_limit(service):
        found.append("must set a memory limit (`mem_limit` or `deploy.resources.limits.memory`)")
    return found


def _host_access_violations(service: dict) -> list[str]:
    # Any joined namespace counts, not only `host`: `container:<id>` and `service:<name>` reach other workloads.
    found = [f"`{k}: {service[k]}` shares a host namespace" for k in _HOST_NAMESPACE_KEYS
             if service.get(k) and service[k] not in _ISOLATED_MODES]
    for key in ("privileged", "cap_add", "devices"):
        if service.get(key):
            found.append(f"`{key}` is not allowed")
    return found


def _bind_mount_violations(service: dict) -> list[str]:
    return [f"volume {v!r} mounts a host path" for v in service.get("volumes") or [] if _is_host_mount(v)]


def _is_host_mount(volume: object) -> bool:
    if isinstance(volume, dict):
        return volume.get("type") == "bind"
    source = str(volume).split(":", 1)[0]
    return source.startswith(("/", ".", "~")) or "docker.sock" in str(volume)


def _has_memory_limit(service: dict) -> bool:
    limits = ((service.get("deploy") or {}).get("resources") or {}).get("limits") or {}
    return bool(service.get("mem_limit") or limits.get("memory"))


def render_compose(template: str, artifact_ref: str) -> tuple[str, str | None]:
    """The compose text, or why it may not run: an unknown placeholder or a refused construct."""
    try:
        compose_yaml = template.format(artifact_ref=artifact_ref)
    except KeyError as exc:
        return "", f"compose template contains unknown placeholder: {exc}"
    if violations := compose_violations(compose_yaml):
        return compose_yaml, "compose file refused: " + "; ".join(violations)
    return compose_yaml, None
