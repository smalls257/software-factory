"""What a deploy compose file may contain: known-safe keys only.

Violation prevented: Leaky Narrative at the host boundary. A denylist of dangerous options misses
whatever the next compose release adds (`env_file`, `volumes_from`, a named volume that is really a
bind of `/`), so everything not listed here is refused (F-20).
"""

from __future__ import annotations

_TOP_LEVEL_KEYS = frozenset({"services", "name", "version", "volumes", "networks"})
_SERVICE_KEYS = frozenset({
    "image", "command", "entrypoint", "environment", "ports", "expose", "restart", "user", "read_only",
    "cap_drop", "security_opt", "mem_limit", "memswap_limit", "mem_reservation", "cpus", "pids_limit",
    "deploy", "healthcheck", "working_dir", "labels", "volumes", "tmpfs", "networks", "depends_on", "init",
    "stop_grace_period", "container_name", "hostname", "tty", "stdin_open",
    # Rejected with their own, more specific reasons by the gate; listed so those reasons are the ones reported.
    "privileged", "cap_add", "devices", "network_mode", "pid", "ipc", "userns_mode",
})
_SAFE_SECURITY_OPTS = frozenset({"no-new-privileges", "no-new-privileges:true", "no-new-privileges=true"})
_LOOPBACK = "127.0.0.1"


def top_level_violations(document: dict) -> list[str]:
    unknown = [f"top-level `{key}` is not allowed" for key in document if key not in _TOP_LEVEL_KEYS]
    return [*unknown, *_plain_definitions(document, "volumes"), *_plain_definitions(document, "networks")]


def _plain_definitions(document: dict, section: str) -> list[str]:
    definitions = document.get(section) or {}
    if not isinstance(definitions, dict):
        return [f"top-level `{section}` must be a mapping"]
    return [f"{section[:-1]} '{name}' must be a plain definition (no driver, driver_opts or external)"
            for name, body in definitions.items() if body]


def service_key_violations(service: dict) -> list[str]:
    unknown = [f"`{key}` is not an allowed service key" for key in service if key not in _SERVICE_KEYS]
    return [*unknown, *_port_violations(service), *_security_opt_violations(service)]


def _security_opt_violations(service: dict) -> list[str]:
    return [f"`security_opt: {opt}` weakens the sandbox" for opt in service.get("security_opt") or []
            if str(opt) not in _SAFE_SECURITY_OPTS]


def _port_violations(service: dict) -> list[str]:
    return [f"port {port!r} publishes on every interface; bind it to {_LOOPBACK}"
            for port in service.get("ports") or [] if not _port_is_private(port)]


def _port_is_private(port: object) -> bool:
    if isinstance(port, dict):
        return port.get("published") is None or port.get("host_ip") == _LOOPBACK
    parts = str(port).split(":")
    return len(parts) == 1 or parts[0] == _LOOPBACK
