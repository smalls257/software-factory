"""Sandbox dispatcher — routes to the active backend based on FACTORY_SANDBOX_MODE.

  local  (default) — clones into a host temp dir; isolation via FACTORY_ISOLATION
  docker           — one Docker container per run; isolation via container boundary
  codespaces       — one GitHub Codespace per run, driven through the `gh` CLI

Configure in .env:
    FACTORY_SANDBOX_MODE=local   # or docker, codespaces
    FACTORY_ISOLATION=none       # or unix_user (local mode only)

This is the whole port callers may use. Nothing outside the backend modules may
assume a Docker CLI, a host bind-mount, or a local filesystem: a caller that
does works in one mode and silently breaks in the next.
"""

from __future__ import annotations

import importlib
import os
import subprocess
from collections.abc import Callable
from types import ModuleType

from factory.agent_workspace._secret_guard import refuse_unresolved
from factory.engines.types import EngineName, EngineSupport, EngineToolchain
from factory.result import Result
# Exported for callers that need the in-sandbox workspace path (container modes).
# In local mode this constant is unused but kept for import compatibility.
CONTAINER_WORKSPACE = "/workspace/repo"

_BACKENDS = {
    "local": "factory.agent_workspace.local",
    "docker": "factory.agent_workspace.docker",
    "codespaces": "factory.agent_workspace.codespaces",
}
# Backends differ in what a sandbox needs at creation time; forward only that.
_CREATE_ARGS = {
    "local": ("on_output",),
    "docker": ("image", "on_output", "run_id", "egress_allowlist"),
    "codespaces": ("on_output", "run_id", "egress_allowlist"),
}


def _sandbox_mode() -> str:
    # Read per call, not at import: the worker loads factory/.env in main(),
    # after this module is imported.
    return os.environ.get("FACTORY_SANDBOX_MODE", "local").strip().lower()


def _backend() -> ModuleType:
    return _backend_for(_sandbox_mode())


def _backend_for(mode: str) -> ModuleType:
    if mode not in _BACKENDS:
        # An unknown mode must not degrade to local: that would run an agent on
        # the host while the operator believes it is sandboxed.
        raise ValueError(
            f"unknown FACTORY_SANDBOX_MODE {mode!r}; expected one of {sorted(_BACKENDS)}"
        )
    return importlib.import_module(_BACKENDS[mode])


def _require_image(image: str | None) -> None:
    # Docker mode picks a toolchain; local mode clones onto the host and has
    # none to pick. So the image is required *here* and not in the signature
    # -- the caller that knows the stack is the one that must name it.
    if not image:
        raise ValueError(
            "docker sandbox mode requires an explicit image; the caller must "
            "resolve one from its stack via _sandbox_image(). There is no "
            "default image -- a default is indistinguishable from a correct "
            "answer once the container is running."
        )


def _refuse_allowlist(egress_allowlist: list[str] | None) -> None:
    # Local mode runs on the host with no sidecar, so it cannot honour an
    # allowlist. Silently dropping it would claim a perimeter that isn't there.
    if egress_allowlist:
        raise ValueError(
            "local sandbox mode cannot enforce an egress allowlist "
            f"({len(egress_allowlist)} entries requested); use FACTORY_SANDBOX_MODE=docker"
        )


def engine_support(
    image: str | None, binaries: dict[EngineName, str], mode: str | None = None,
) -> Result[EngineSupport]:
    """What the sandbox for `mode` (default: the active one) can run, before any sandbox exists.

    `mode` is explicit because setup checks support before it points FACTORY_SANDBOX_MODE at
    the run's mode.
    """
    backend = _backend() if mode is None else _backend_for(mode)
    return backend.engine_support(image, binaries)


def resolve_toolchains(
    sandbox_id: str | None, declared: dict[str, EngineToolchain], mode: str | None = None,
) -> dict[str, EngineToolchain]:
    """The declared toolchains as this created sandbox really has them.

    Only a backend whose paths are unknowable until the sandbox exists (Codespaces) defines the
    hook; for the others the declaration is already exact.
    """
    backend = _backend() if mode is None else _backend_for(mode)
    resolve = getattr(backend, "resolve_toolchains", None)
    return declared if resolve is None else resolve(sandbox_id, declared)


def create_sandbox(
    repo_url: str,
    branch: str,
    env_vars: dict[str, str],
    image: str | None = None,
    on_output: Callable[[str], None] | None = None,
    run_id: str | None = None,
    egress_allowlist: list[str] | None = None,
) -> tuple[str | None, str]:
    """Clone repo and set up the workspace. Returns (sandbox_id_or_None, workspace_path)."""
    refuse_unresolved(env_vars)
    mode = _sandbox_mode()
    if mode == "docker":
        _require_image(image)
    if mode == "local":
        _refuse_allowlist(egress_allowlist)
    offered = {"image": image, "on_output": on_output, "run_id": run_id, "egress_allowlist": egress_allowlist}
    forwarded = {name: offered[name] for name in _CREATE_ARGS.get(mode, ())}
    return _backend().create_sandbox(repo_url, branch, env_vars, **forwarded)


def destroy_sandbox(sandbox_id: str | None, workspace: str) -> None:
    """Tear down the sandbox and remove the workspace directory."""
    return _backend().destroy_sandbox(sandbox_id, workspace)


def exec_in_sandbox(
    sandbox_id: str | None,
    cmd: list[str],
    cwd: str = CONTAINER_WORKSPACE,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command inside the sandbox, or locally in local mode.

    `timeout` None keeps the backend default (container modes: EXEC_TIMEOUT_SECONDS,
    exit 124 on expiry; local: unbounded). Set, container modes report exit 124 and
    local raises subprocess.TimeoutExpired.
    """
    bound = {} if timeout is None else {"timeout": timeout}
    return _backend().exec_in_sandbox(sandbox_id, cmd, cwd=cwd, **bound)


def interactive_argv(
    sandbox_id: str | None,
    cmd: list[str],
    env: dict[str, str],
    cwd: str = CONTAINER_WORKSPACE,
    isolation: object | None = None,
) -> list[str]:
    """argv that runs `cmd` in the sandbox with stdin held open.

    For callers that own the process lifecycle (an async runner that cannot take
    a ready-made Popen). Everyone else should use open_interactive_process.
    """
    refuse_unresolved(env)
    return _backend().interactive_argv(sandbox_id, cmd, env, cwd, isolation)


def open_interactive_process(
    sandbox_id: str | None,
    cmd: list[str],
    env: dict[str, str],
    cwd: str = CONTAINER_WORKSPACE,
    isolation: object | None = None,
) -> subprocess.Popen:
    """Start `cmd` in the sandbox with piped stdin/stdout/stderr."""
    refuse_unresolved(env)
    return _backend().open_interactive_process(sandbox_id, cmd, env, cwd, isolation)


def write_sandbox_file(sandbox_id: str | None, path: str, content: str) -> None:
    """Write `content` to `path` inside the sandbox, creating parent directories."""
    return _backend().write_sandbox_file(sandbox_id, path, content)


def read_sandbox_file(sandbox_id: str | None, path: str) -> str | None:
    """File content from inside the sandbox, or None when the file does not exist."""
    return _backend().read_sandbox_file(sandbox_id, path)


def host_url_for_sandbox(url: str) -> str:
    """The URL a sandbox uses to reach a service the host reaches at `url`."""
    return _backend().host_url_for_sandbox(url)


def sweep_orphaned_sandboxes() -> None:
    """Clean up stale sandboxes from a previous worker run."""
    _backend().sweep_orphaned_sandboxes()
