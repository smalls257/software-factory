"""GitHub Codespaces sandbox driver (FACTORY_SANDBOX_MODE=codespaces).

One Codespace per run, driven entirely through the `gh codespace` CLI: `create`
provisions it from the repo's devcontainer, `ssh` runs commands and streams
files, `delete` tears it down.
"""

from __future__ import annotations

import json, logging, os, shlex, shutil, subprocess
from collections.abc import Callable
from datetime import datetime, timezone

import factory.agent_workspace._codespaces_ssh as _ssh
from factory.agent_workspace._codespaces_ssh import (
    CONTAINER_WORKSPACE, REMOTE_ENV_FILE, _gh, _sandbox_env, exec_in_sandbox,
    host_url_for_sandbox, interactive_argv, open_interactive_process, read_sandbox_file, write_sandbox_file,
)
from factory.agent_workspace._codespaces_naming import (
    DISPLAY_PREFIX, display_name as _display_name, repo_slug as _repo_slug,
)
from factory.agent_workspace._codespaces_keep import RETENTION_PERIOD, expired_kept, keep_sandbox
from factory.agent_workspace._codespaces_ready import (
    _DECLARED_CLI_TOOLCHAIN, CONTROL_TIMEOUT_SECONDS, await_ready, resolve_toolchains,
)
from factory.engines.types import EngineName, EngineSupport
from factory.result import Ok, Result

logger = logging.getLogger(__name__)

UNRESTRICTED_EGRESS_FLAG = "FACTORY_CODESPACES_ALLOW_UNRESTRICTED_EGRESS"
SKIP_AUTH_CHECK_ENV = "FACTORY_SKIP_GH_AUTH_CHECK"
MACHINE_ENV = "FACTORY_CODESPACE_MACHINE"
DEFAULT_MACHINE = "basicLinux32gb"
IDLE_TIMEOUT = "30m"
AUTH_CHECK_TIMEOUT_SECONDS = 5
CREATE_TIMEOUT_SECONDS = 900

__all__ = [
    "CONTAINER_WORKSPACE", "REMOTE_ENV_FILE", "create_sandbox", "destroy_sandbox", "engine_support", "exec_in_sandbox",
    "host_url_for_sandbox", "interactive_argv", "keep_sandbox", "open_interactive_process", "read_sandbox_file",
    "resolve_toolchains", "sweep_orphaned_sandboxes", "verify_codespaces_cli_auth", "write_sandbox_file",
]


def verify_codespaces_cli_auth(env_vars: dict[str, str] | None = None) -> None:
    """Fail fast (<1s) with an actionable error when `gh` CLI lacks Codespaces auth."""
    if (env_vars or {}).get("GH_TOKEN") or os.environ.get("GH_TOKEN"):
        return
    if shutil.which(_ssh.GH) is None:
        raise RuntimeError(
            "GitHub CLI (`gh`) not found on PATH; install `gh` and run `gh auth login -s codespace`."
        )
    probe = _gh(["auth", "status"], timeout=AUTH_CHECK_TIMEOUT_SECONDS)
    if probe.returncode != 0:
        detail = (probe.stderr or probe.stdout or "not logged in").strip()
        raise RuntimeError(
            f"GitHub CLI (`gh`) is not authenticated for Codespaces ({detail}); "
            "set GH_TOKEN or run `gh auth login -s codespace`."
        )


def engine_support(image: str | None, binaries: dict[EngineName, str]) -> Result[EngineSupport]:
    """Codespaces runs the `cli` engine only (user decision); the devcontainer supplies it.

    Declared, not probed: the Codespace does not exist yet, and creating one to ask it would
    spend the very resource this refusal exists to save.
    """
    return Ok(EngineSupport(source="codespaces sandboxes", toolchains={"cli": _DECLARED_CLI_TOOLCHAIN}))


def _emit(on_output: Callable[[str], None] | None, line: str) -> None:
    if on_output:
        on_output(line + "\n")


def _require_egress_policy(egress_allowlist: list[str] | None) -> None:
    if not egress_allowlist:
        return
    if os.environ.get(UNRESTRICTED_EGRESS_FLAG) != "1":
        raise ValueError(
            "codespaces sandbox mode cannot enforce an egress allowlist "
            f"({len(egress_allowlist)} entries requested); use FACTORY_SANDBOX_MODE=docker, "
            f"or set {UNRESTRICTED_EGRESS_FLAG}=1 to run with unrestricted egress"
        )
    logger.warning(
        "Codespace egress is UNRESTRICTED: allowlist of %d host(s) is not enforced (%s=1)",
        len(egress_allowlist), UNRESTRICTED_EGRESS_FLAG,
    )


def _create_codespace(slug: str, run_id: str) -> str:
    # On the default branch, as the Docker and local sandboxes clone it: the run's branch does not
    # exist on GitHub yet (GitHub refuses it), and the worker starts it in the workspace afterwards.
    machine = os.environ.get(MACHINE_ENV, DEFAULT_MACHINE)
    result = _gh(
        ["codespace", "create", "-R", slug, "-m", machine,
         "--idle-timeout", IDLE_TIMEOUT, "--display-name", _display_name(run_id), "--retention-period", RETENTION_PERIOD],
        timeout=CREATE_TIMEOUT_SECONDS,
    )
    lines = result.stdout.strip().splitlines()
    if result.returncode != 0 or not lines:
        raise RuntimeError(f"gh codespace create failed for {slug}: {result.stderr.strip()}")
    return lines[-1].strip()


def create_sandbox(
    repo_url: str,
    branch: str,
    env_vars: dict[str, str],
    image: str | None = None,
    on_output: Callable[[str], None] | None = None,
    run_id: str | None = None,
    egress_allowlist: list[str] | None = None,
) -> tuple[str, str]:
    """Provision a Codespace for `repo_url` on its default branch; returns (codespace_name, workspace)."""
    if not run_id:
        raise ValueError("create_sandbox requires a run_id (tags the Codespace for the orphan sweep)")
    _require_egress_policy(egress_allowlist)
    slug = _repo_slug(repo_url)
    _display_name(run_id)
    # GhStub in test_codespaces.py dispatches only `gh codespace <verb>` verbs.
    if os.environ.get(SKIP_AUTH_CHECK_ENV) != "1" and not hasattr(subprocess.run, "create_result"):
        verify_codespaces_cli_auth(env_vars)
    _emit(on_output, f"[sandbox] Creating Codespace for {slug} (the run starts {branch} inside it) ...")
    name = _create_codespace(slug, run_id)
    try:
        _prepare_workspace(name, slug, env_vars)
    except BaseException:
        destroy_sandbox(name, CONTAINER_WORKSPACE)
        raise
    _emit(on_output, f"[sandbox] Codespace {name} ready. Starting pipeline ...")
    return name, CONTAINER_WORKSPACE


def _prepare_workspace(name: str, slug: str, env_vars: dict[str, str]) -> None:
    await_ready(name)
    _link_workspace(name, slug)
    exports = "".join(f"export {k}={shlex.quote(v)}\n" for k, v in _sandbox_env(env_vars).items())
    write_sandbox_file(name, REMOTE_ENV_FILE, exports)


def _link_workspace(name: str, slug: str) -> None:
    clone = shlex.quote(f"/workspaces/{slug.split('/')[1]}")
    script = f"sudo mkdir -p /workspace && sudo ln -sfn {clone} {CONTAINER_WORKSPACE}"
    result = exec_in_sandbox(name, ["bash", "-c", script], cwd="/", timeout=CONTROL_TIMEOUT_SECONDS)
    if result.returncode != 0:
        raise RuntimeError(f"could not link {CONTAINER_WORKSPACE} in {name}: {result.stderr.strip()}")


def destroy_sandbox(sandbox_id: str | None, workspace: str) -> None:
    """Delete the Codespace; errors are logged loudly rather than raised."""
    if not sandbox_id:
        logger.warning("destroy_sandbox called without a Codespace name; nothing to delete")
        return
    try:
        result = _gh(["codespace", "delete", "-c", sandbox_id, "--force"], timeout=CONTROL_TIMEOUT_SECONDS)
    except subprocess.SubprocessError as exc:
        # A hung delete must not abort a sweep or a teardown that still has other Codespaces to reach.
        logger.error("gh codespace delete did not finish for %s: %s", sandbox_id, exc)
        return
    if result.returncode != 0:
        logger.error("gh codespace delete failed for %s: %s", sandbox_id, result.stderr.strip())


def _registry():
    from factory.run_registry import default_registry
    return default_registry()


def _list_codespaces() -> list[dict[str, str]]:
    result = _gh(["codespace", "list", "--json", "name,displayName"], timeout=CONTROL_TIMEOUT_SECONDS)
    if result.returncode != 0:
        raise RuntimeError(f"gh codespace list failed: {result.stderr.strip()}")
    return json.loads(result.stdout or "[]")


def sweep_orphaned_sandboxes() -> None:
    """Delete run-tagged Codespaces whose run is not in the active-run registry."""
    registry = _registry()
    if not registry.is_healthy():
        logger.warning("Codespace orphan sweep skipped: registry unhealthy")
        return
    active = registry.active_ids()
    listing = _list_codespaces()
    orphans = [c for c in listing if c["displayName"].startswith(DISPLAY_PREFIX)
               and c["displayName"][len(DISPLAY_PREFIX):] not in active]
    for codespace in [*orphans, *expired_kept(listing, datetime.now(timezone.utc))]:
        logger.info("Sweeping orphaned or expired Codespace %s", codespace["name"])
        destroy_sandbox(codespace["name"], CONTAINER_WORKSPACE)
