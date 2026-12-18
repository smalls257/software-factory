"""Local sandbox backend — clones into a host temp directory, no Docker container.

Isolation is provided by the configured FACTORY_ISOLATION strategy (see
factory/isolation/). Default is 'none' (current user); set to 'unix_user'
once the agent-factory OS user is provisioned on the host.

Setup for unix_user isolation:
    sudo useradd -r -s /bin/bash -d /dev/null agent-factory
    echo "$(whoami) ALL=(agent-factory) NOPASSWD: ALL" | sudo tee /etc/sudoers.d/factory-agent
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable

from factory.engines.types import EngineName, EngineSupport, EngineToolchain
from factory.result import Err, Ok, Result

logger = logging.getLogger(__name__)

CLONE_TIMEOUT_SECONDS = int(os.environ.get("CLONE_TIMEOUT_SECONDS", "120"))


def create_sandbox(
    repo_url: str,
    branch: str,
    env_vars: dict[str, str],
    on_output: Callable[[str], None] | None = None,
) -> tuple[None, str]:
    """Clone repo into a host temp directory and return (None, workspace_path).

    Returns None for container_id — downstream code (_shared.py)
    already handles container_id=None as the local execution path.
    """
    # Use /tmp explicitly — macOS $TMPDIR (/var/folders/…) has 0700 parent dirs
    # that the agent user can't traverse.  /tmp is drwxrwxrwt (world-accessible).
    run_dir = tempfile.mkdtemp(prefix="factory-", dir="/tmp")
    # Open up run_dir itself so the agent user can create the repo subdir.
    # Sticky bit ensures only each entry's owner can delete it.
    os.chmod(run_dir, 0o1777)
    repo_dir = os.path.join(run_dir, "repo")

    # prepare_workspace creates repo_dir as the agent user — do this before
    # cloning so the cloned files are owned by the right user from the start.
    _apply_isolation(repo_dir)

    _emit(on_output, f"[sandbox] Cloning {repo_url} ...")
    t0 = time.monotonic()

    _clone_repo(repo_url, repo_dir, env_vars, on_output)

    t_clone = time.monotonic() - t0
    _emit(on_output, f"[sandbox] Clone complete ({t_clone:.1f}s). Starting pipeline ...")
    logger.info("⏱ sandbox/clone: %.1fs  workspace=%s", t_clone, repo_dir)

    return None, repo_dir


def destroy_sandbox(container_id: None, workspace: str) -> None:
    """Remove the temp run directory, restoring ownership first if needed."""
    run_dir = os.path.dirname(workspace)
    from factory.isolation import get_isolation
    get_isolation().cleanup_workspace(workspace)
    t0 = time.monotonic()
    shutil.rmtree(run_dir, ignore_errors=True)
    logger.info("⏱ sandbox/destroy: %.1fs", time.monotonic() - t0)


def exec_in_sandbox(
    container_id: None,
    cmd: list[str],
    cwd: str,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command in the local workspace, wrapped with the active isolation strategy."""
    from factory.isolation import get_isolation
    wrapped = get_isolation().wrap_command(cmd)
    if timeout is None:
        return subprocess.run(wrapped, capture_output=True, text=True, cwd=cwd)
    # Not subprocess.run(timeout=): it kills only sudo and orphans the agent-user command.
    from factory.isolation.bounded_run import run_bounded
    return run_bounded(wrapped, cwd=cwd, env=None, timeout=timeout)


def host_url_for_sandbox(url: str) -> str:
    """The sandbox shares the host's network, so every URL is already reachable."""
    return url


def interactive_argv(
    sandbox_id: None,
    cmd: list[str],
    env: dict[str, str],
    cwd: str,
    isolation: object | None = None,
) -> list[str]:
    """`cmd` wrapped by the isolation strategy (the caller's, else the active one)."""
    from factory.isolation import get_isolation
    strategy = isolation if isolation is not None else get_isolation()
    return strategy.wrap_command(cmd)


def open_interactive_process(
    sandbox_id: None,
    cmd: list[str],
    env: dict[str, str],
    cwd: str,
    isolation: object | None = None,
) -> subprocess.Popen:
    return subprocess.Popen(
        interactive_argv(sandbox_id, cmd, env, cwd, isolation),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=cwd, env=env, start_new_session=True,
    )


def write_sandbox_file(sandbox_id: None, path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as handle:
        handle.write(content)


def read_sandbox_file(sandbox_id: None, path: str) -> str | None:
    """File content, or None when the file does not exist."""
    try:
        with open(path) as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def engine_support(image: str | None, binaries: dict[EngineName, str]) -> Result[EngineSupport]:
    """Engines the worker host can run, probed from the binaries the pin names."""
    toolchains: dict[EngineName, EngineToolchain] = {}
    for engine, binary in binaries.items():
        if shutil.which(binary) is None:
            return Err(f"engine {engine!r} binary {binary!r} was not found on the worker host")
        toolchains[engine] = _host_toolchain(engine)
    return Ok(EngineSupport(source="local sandbox", toolchains=toolchains))


# The host declares its pi MCP adapter through this; unset, pi refuses a plan that submits through it.
PI_MCP_ADAPTER_ENV = "FACTORY_PI_MCP_ADAPTER"


def _host_toolchain(engine: EngineName) -> EngineToolchain:
    home = os.path.expanduser("~")
    adapter = os.environ.get(PI_MCP_ADAPTER_ENV) if engine == "pi" else None
    return EngineToolchain(version="host", home=home, artifact_root=os.path.join(home, ".factory-artifacts"),
                           mcp_adapter=adapter or None)


def sweep_orphaned_sandboxes() -> None:
    """Remove stale factory temp directories left by previous worker runs."""
    # Sandboxes are always created in /tmp (not $TMPDIR, which is user-private
    # on macOS and inaccessible to the agent user).
    tmp_root = "/tmp"
    if not os.path.isdir(tmp_root):
        return
    cutoff = time.time() - 86_400  # older than 24 hours
    swept = 0
    for entry in os.scandir(tmp_root):
        if entry.name.startswith("factory-") and entry.is_dir():
            if entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry.path, ignore_errors=True)
                swept += 1
    if swept:
        logger.info("Swept %d orphaned local sandbox director(ies) from %s", swept, tmp_root)


def _clone_repo(
    repo_url: str,
    repo_dir: str,
    env_vars: dict[str, str],
    on_output: Callable[[str], None] | None,
) -> None:
    """Clone repo_url into repo_dir, injecting GITHUB_TOKEN auth when available."""
    token = env_vars.get("GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
    auth_url = repo_url.replace("https://", f"https://x-access-token:{token}@") if token else repo_url

    # Build the git clone argv. FACTORY_CLONE_FILTER defaults to partial clone
    # (--filter=blob:none), which preserves git history for `git diff <base>...HEAD`.
    # Set the env var to an empty string to force a full clone.
    clone_filter = os.environ.get("FACTORY_CLONE_FILTER", "--filter=blob:none").strip()
    clone_argv = ["git", "clone"]
    if clone_filter:
        clone_argv.append(clone_filter)
    clone_argv += [auth_url, repo_dir]

    from factory.isolation import get_isolation
    clone_cmd = get_isolation().wrap_command(clone_argv)
    
    env = os.environ.copy()
    # Override HOME so git doesn't try to read the host user's global config
    # and fail with permission denied.
    env["HOME"] = os.path.dirname(repo_dir)

    result = subprocess.run(
        clone_cmd,
        capture_output=True,
        text=True,
        env=env,
        timeout=CLONE_TIMEOUT_SECONDS,
    )

    # Always forward clone output regardless of success — it's useful context.
    for line in (result.stdout + result.stderr).splitlines():
        # Strip the auth token from any error output before forwarding.
        safe_line = line.replace(token, "***") if token else line
        _emit(on_output, f"[clone] {safe_line}")
        logger.debug("git clone: %s", safe_line)

    if result.returncode != 0:
        safe_err = result.stderr.replace(token, "***") if token else result.stderr
        raise RuntimeError(f"git clone failed: {safe_err.strip()}")


def _apply_isolation(workspace: str) -> None:
    """Transfer workspace ownership to the agent user if isolation requires it."""
    from factory.isolation import get_isolation
    get_isolation().prepare_workspace(workspace)


def _emit(on_output: Callable[[str], None] | None, line: str) -> None:
    if on_output:
        on_output(line + "\n")
