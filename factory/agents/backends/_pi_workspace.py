"""PI workspace staging: write config and extensions into the sandbox before launch, and clean up after."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable

from factory import agent_workspace
from factory.docker import warm_mcp_cache
from factory.engines import platform_servers
from factory.engines.submit_staging import SUBMIT_SERVER_NAME, scratch_toolchain, stage_submit_server
from factory.engines.types import EngineToolchain, OutputContract
from factory.result import Err, Ok

from factory.agents.backends._pi_config import (
    CONTAINER_WORKSPACE,
    _detect_base_url,
    _detect_mcp_servers,
    _mcp_json,
    _models_json,
    _resolve_context_window,
)
from factory.agents.backends._pi_outcomes import (
    PIExtensionNotLoaded,
)


# ── PI workspace config injection ────────────────────────────────────────────

def _write_file_local(path: str, content: str) -> str:
    """Write a file into the workspace, using the agent user when isolation requires it."""
    from factory.isolation import get_isolation
    from factory.isolation.unix_user import UnixUserIsolation, AGENT_USER
    isolation = get_isolation()
    if isinstance(isolation, UnixUserIsolation):
        # Workspace is owned by agent-factory — write via sudo tee.
        subprocess.run(
            ["sudo", "-u", AGENT_USER, "mkdir", "-p", os.path.dirname(path)],
            check=True,
        )
        result = subprocess.run(
            ["sudo", "-u", AGENT_USER, "tee", path],
            input=content, text=True, capture_output=True, timeout=10,
        )
        if result.returncode != 0:
            raise OSError(f"Failed to write {path} as {AGENT_USER}: {result.stderr}")
    else:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
    return path


@dataclass
class PiConfigFiles:
    """What `_write_pi_config` left behind: host paths and sandbox paths, removed by different means."""

    host_paths: list[str] = field(default_factory=list)
    sandbox_paths: list[str] = field(default_factory=list)


def _agent_home(container_id: str | None, workspace: str, toolchain: EngineToolchain | None) -> str:
    # Locally HOME is pinned to the workspace (see _build_invocation); in a sandbox the manifest owns it.
    if not container_id:
        return workspace
    if toolchain is None:
        raise RuntimeError("a sandboxed pi run needs the run's toolchain: its home directory is declared by the image")
    return toolchain.home


def _config_writer(container_id: str | None, files: PiConfigFiles) -> Callable[[str, str], None]:
    def write(path: str, content: str) -> None:
        if container_id:
            agent_workspace.write_sandbox_file(container_id, path, content)
            files.sandbox_paths.append(path)
        else:
            files.host_paths.append(_write_file_local(path, content))
    return write


def _pi_mcp_servers(
    container_id: str | None, env: dict, write: Callable[[str, str], None],
    submit: OutputContract | None, toolchain: EngineToolchain | None, repo_dir: str = "",
) -> dict:
    servers = {**(_detect_mcp_servers(env) or {}), **_platform_servers(container_id, env, write, toolchain, repo_dir)}
    if submit is None:
        return servers
    match stage_submit_server(submit, toolchain or scratch_toolchain(), write, local_python=None if container_id else sys.executable):
        case Ok(staged):
            # directTools registers the submit tool under its own name instead of behind the adapter's proxy tool.
            servers[SUBMIT_SERVER_NAME] = {**staged.server, "directTools": True}
            return servers
        case Err(error):
            raise RuntimeError(f"cannot stage the submit server for pi: {error}")


def _platform_servers(
    container_id: str | None, env: dict, write: Callable[[str, str], None], toolchain: EngineToolchain | None, repo_dir: str,
) -> dict:
    granted = platform_servers.granted_servers(env)
    staged = platform_servers.stage_platform_servers(
        granted, toolchain or scratch_toolchain(), write, repo_dir, python="python3" if container_id else sys.executable)
    # Direct tools keep their own names (get_diff), the names the agent's prompt uses.
    return {key: {**entry, "directTools": True} for key, entry in staged.items()}


def with_submit_hint(system_prompt: str, submit: OutputContract | None) -> str:
    """Name the submit tool as pi offers it. The deleted per-agent extensions told the model to call
    it as its final action; the CLI engine still appends this hint, and pi must not be left without it."""
    if submit is None or not submit.submit_tool:
        return system_prompt
    hint = f"Call the `{submit.submit_tool}` tool as your final action to submit your report. Do not write the report as text."
    return f"{system_prompt}\n\n{hint}" if system_prompt else hint


def _write_pi_config(
    container_id: str | None, workspace: str, env: dict,
    toolchain: EngineToolchain | None = None, submit: OutputContract | None = None,
) -> PiConfigFiles:
    """Write .pi/agent/models.json (custom provider) and .pi/mcp.json, the submit server included.

    The system prompt travels as --system-prompt, not SYSTEM.md, so it replaces pi's default
    prompt rather than appending to it.
    """
    files, home = PiConfigFiles(), _agent_home(container_id, workspace, toolchain)
    repo_dir, write = (CONTAINER_WORKSPACE if container_id else workspace), _config_writer(container_id, files)
    api_key, model = env.get("OPENAI_API_KEY"), env.get("PI_MODEL")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY missing from agent env; provider env_vars must set it")
    if base_url := _detect_base_url(env):
        write(f"{home}/.pi/agent/models.json", _models_json(
            agent_workspace.host_url_for_sandbox(base_url) if container_id else base_url,
            api_key, model, _resolve_context_window(env, model)))
    if servers := _pi_mcp_servers(container_id, env, write, submit, toolchain, repo_dir):
        _exclude_pi_dir_from_git(container_id, repo_dir)
        write(f"{repo_dir}/.pi/mcp.json", _mcp_json(servers))
        if submit is not None:
            _warm_submit_cache(container_id, workspace, repo_dir, home)
    return files


def _require_extensions_present(container_id: str | None, pi_flags: list[str]) -> None:
    """pi skips an -e path that does not exist without a word, so a live sandbox ran with no submit
    tool when a tmpfs hid the adapter. Every named extension must be there before pi starts."""
    paths = [pi_flags[i + 1] for i, flag in enumerate(pi_flags[:-1]) if flag in ("-e", "--extension")]
    if not paths:
        return
    missing = [path for path in paths if not _extension_file_exists(container_id, path)]
    if missing:
        raise PIExtensionNotLoaded(log_label="launch", stderr_line=f"extension file not found: {', '.join(missing)}")


def _extension_file_exists(container_id: str | None, path: str) -> bool:
    if not container_id:
        return os.path.isfile(path)
    return agent_workspace.exec_in_sandbox(container_id, ["test", "-f", path]).returncode == 0


def _warm_submit_cache(container_id: str | None, workspace: str, repo_dir: str, home: str) -> None:
    """Pre-register the submit tool: a cold adapter cache means no direct tools on the first turn."""
    argv = ["python3", "/warm_mcp_cache.py", "--mcp-json", f"{repo_dir}/.pi/mcp.json", "--cache", f"{home}/.pi/agent/mcp-cache.json"]
    if container_id:
        result = agent_workspace.exec_in_sandbox(container_id, argv, cwd=repo_dir)
    else:
        from factory.isolation import get_isolation  # the workspace may belong to the agent user
        argv = get_isolation().wrap_command([sys.executable, warm_mcp_cache.__file__, *argv[2:]])
        result = subprocess.run(argv, capture_output=True, text=True, cwd=workspace, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(f"could not warm the pi MCP cache for the submit tool: {result.stderr.strip()}")


_EXCLUDE_PI_DIR_SCRIPT = (
    'mkdir -p .git/info && { grep -qxF ".pi/" .git/info/exclude 2>/dev/null '
    '|| echo ".pi/" >> .git/info/exclude; }'
)


def _exclude_pi_dir_from_git(container_id: str | None, repo_dir: str) -> None:
    """Make git ignore .pi/ in this clone so MCP tokens cannot reach a customer PR.

    Deleting the file after the run is not enough: a crash or kill skips the
    cleanup, and the commit node stages with `git add -A`.
    """
    command = ["sh", "-c", _EXCLUDE_PI_DIR_SCRIPT]
    # A local run has no sandbox to exec into; the clone is on this host.
    result = (agent_workspace.exec_in_sandbox(container_id, command, cwd=repo_dir) if container_id
              else subprocess.run(command, capture_output=True, text=True, cwd=repo_dir))
    if result.returncode != 0:
        raise RuntimeError(
            f"Could not exclude .pi/ from git in {repo_dir}: {result.stderr.strip()}")
