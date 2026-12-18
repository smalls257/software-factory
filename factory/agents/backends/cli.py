"""CLI-engine backend (`<bin> -p ... --output-format stream-json --verbose`); the binary name comes from the pin."""

from __future__ import annotations

import asyncio, json, logging, os, shutil, subprocess, sys, time, uuid
from typing import TYPE_CHECKING, Any
import anyio

from factory import agent_workspace
from factory.engine_launch import record_engine_launch
from factory.engines import platform_servers
from factory.engines.selection import ENGINE_BIN_KEY
from factory.engines.submit_staging import SUBMIT_SERVER_NAME, StagedSubmit, scratch_toolchain, stage_submit_server
from factory.engines.types import EngineToolchain, OutputContract
from factory.result import Err, Ok
from factory.agents.backends._cli_env import (
    build_cli_argv, forwarded_sandbox_env, parse_org_mcp_servers, resolve_positive_int, sanitize_cli_env,
)
from factory.agents.backends._cli_bridge import invoke_local_bridge as _invoke_local_bridge  # noqa: F401
from factory.agents.backends._cli_stream import CliRunResult, CliStreamAccumulator, _fire_callback
from factory.agents.backends.pi import (
    CONTAINER_WORKSPACE, PI_MAX_TURNS_DEFAULT, PI_TIMEOUT_SECONDS, _current_output_callback, _finalize_artifacts,
    _iter_lines, _kill_proc_tree, _make_combined_callback, _record_active_process, _render_recipe, _resolve_params, tokens_per_turn,
)

if TYPE_CHECKING:
    from factory.agent_backend import AgentResult

logger = logging.getLogger(__name__)


def _write_target_file(container_id: str | None, path: str, content: str) -> None:
    if container_id:
        agent_workspace.write_sandbox_file(container_id, path, content)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)


def _engine_bin_or_agent_failure(clean_env: dict[str, str]) -> str:
    # No default: any binary name written here would name a vendor in code. It is registry data
    # (the provider's engines.cli.bin), stamped into the env by provider_binding.engine_env.
    binary = clean_env.get(ENGINE_BIN_KEY, "").strip()
    if binary:
        return binary
    from factory.role_runner import AgentExecutionError  # the runner imports this module's callers
    raise AgentExecutionError("cli", 0, "engine_bin_missing", f"{ENGINE_BIN_KEY} is not set: the provider's engines.cli.bin must name the binary")


def _org_mcp_servers_or_agent_failure(clean_env: dict[str, str]) -> dict[str, dict[str, Any]]:
    try:
        return parse_org_mcp_servers(clean_env)
    except ValueError as exc:
        from factory.role_runner import AgentExecutionError  # the runner imports this module's callers
        raise AgentExecutionError("cli", 0, "invalid_mcp_config", str(exc)) from exc


def _submit_server_or_agent_failure(
    container_id: str | None, terminal_tool_name: str, output_file: str,
    submit_schema: dict[str, Any] | None, toolchain: EngineToolchain | None,
) -> StagedSubmit:
    output = OutputContract(submit_tool=terminal_tool_name, output_file=output_file, schema=submit_schema)
    write = lambda path, content: _write_target_file(container_id, path, content)
    match stage_submit_server(output, toolchain or scratch_toolchain(), write, local_python=None if container_id else sys.executable):
        case Ok(staged):
            return staged
        case Err(error):
            from factory.role_runner import AgentExecutionError  # the runner imports this module's callers
            raise AgentExecutionError("cli", 0, "invalid_submit_contract", error)


def _platform_servers_or_agent_failure(
    container_id: str | None, clean_env: dict[str, str], toolchain: EngineToolchain | None, staged: list[str],
    workspace: str,
) -> dict[str, dict[str, Any]]:
    def write(path: str, content: str) -> None:
        _write_target_file(container_id, path, content)
        staged.append(path)
    try:
        granted = platform_servers.granted_servers(clean_env)
    except ValueError as exc:
        from factory.role_runner import AgentExecutionError  # the runner imports this module's callers
        raise AgentExecutionError("cli", 0, "invalid_mcp_config", str(exc)) from exc
    repo_dir = CONTAINER_WORKSPACE if container_id else workspace
    return platform_servers.stage_platform_servers(
        granted, toolchain or scratch_toolchain(), write, repo_dir, python="python3" if container_id else sys.executable)


def _stage_mcp_config(
    container_id: str | None, clean_env: dict[str, str], terminal_tool_name: str | None,
    output_file: str | None, submit_schema: dict[str, Any] | None, toolchain: EngineToolchain | None = None,
    workspace: str = "",
) -> tuple[str | None, list[str], dict[str, dict[str, Any]]]:
    mcp_servers = _org_mcp_servers_or_agent_failure(clean_env)
    staged: list[str] = []
    if terminal_tool_name and output_file:
        submit = _submit_server_or_agent_failure(container_id, terminal_tool_name, output_file, submit_schema, toolchain)
        staged.append(submit.script_path)
        mcp_servers[SUBMIT_SERVER_NAME] = submit.server
    mcp_servers.update(_platform_servers_or_agent_failure(container_id, clean_env, toolchain, staged, workspace))
    if not mcp_servers:
        return None, staged, mcp_servers
    mcp_path = f"/tmp/.factory_cli_mcp_{uuid.uuid4().hex[:10]}.json"
    _write_target_file(container_id, mcp_path, json.dumps({"mcpServers": mcp_servers}, indent=2))
    staged.append(mcp_path)
    return mcp_path, staged, mcp_servers


def _cleanup_staged_files(container_id: str | None, staged_paths: list[str]) -> None:
    if not staged_paths:
        return
    if container_id:
        agent_workspace.exec_in_sandbox(container_id, ["rm", "-f", *staged_paths], cwd="/")
        return
    for path in staged_paths:
        try:
            os.unlink(path)
        except OSError:
            pass


async def _drain_pipes(proc, acc: CliStreamAccumulator, stderr_lines: list[str], callback) -> None:
    async def _out() -> None:
        async for line in _iter_lines(proc.stdout):
            acc.feed_line(line, callback)

    async def _err() -> None:
        async for line in _iter_lines(proc.stderr):
            stderr_lines.append(line)
            _fire_callback(callback, {"type": "_raw", "text": line, "stream": "stderr"})

    async with anyio.create_task_group() as tg:
        tg.start_soon(_out)
        tg.start_soon(_err)


async def _run_cli_process_async(
    argv: list[str], cwd: str | None, run_env: dict[str, str] | None,
    callback, timeout_seconds: int, isolation,
) -> CliRunResult:
    acc, stderr_lines, timed_out = CliStreamAccumulator(), [], False
    async with await anyio.open_process(
        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=cwd, env=run_env, start_new_session=True,
    ) as proc:
        _record_active_process(proc.pid, isolation)
        if proc.stdin is not None:
            await proc.stdin.aclose()
        try:
            with anyio.fail_after(timeout_seconds):
                await _drain_pipes(proc, acc, stderr_lines, callback)
        except TimeoutError:
            timed_out = True
            _kill_proc_tree(proc.pid, isolation)
            await proc.wait()
    _record_active_process(None, None)
    return acc.finalize(returncode=proc.returncode or 0, stderr_lines=stderr_lines, timed_out=timed_out)


def _launch_cli(
    *, container_id: str | None, workspace: str, engine_bin: str, system_prompt: str,
    task_prompt: str, clean_env: dict[str, str], max_turns: int, timeout_s: int,
    mcp_path: str | None, mcp_servers: dict[str, Any], extra_flags: list[str] | None,
    terminal_tool_name: str | None, role_readonly: bool, callback, isolation,
    tools: list[str] | None = None,
) -> CliRunResult:
    if container_id is None and shutil.which(engine_bin) is None and clean_env.get("HOST_CLI_BRIDGE_URL"):
        payload = {"prompt": task_prompt, "system_prompt": system_prompt, "workspace": workspace, "model": clean_env.get("PI_MODEL"), "max_turns": max_turns, "mcp_servers": mcp_servers}
        return _invoke_local_bridge(clean_env["HOST_CLI_BRIDGE_URL"], clean_env.get("HOST_CLI_BRIDGE_TOKEN", ""), payload, callback, timeout_s)
    if container_id is None and isolation is None:
        from factory.isolation import isolation_for_role
        isolation = isolation_for_role({}, clean_env)
    cmd = build_cli_argv(engine_bin=engine_bin, system_prompt=system_prompt, task_prompt=task_prompt, clean_env=clean_env, max_turns=max_turns, mcp_path=mcp_path, extra_flags=extra_flags, terminal_tool_name=terminal_tool_name, role_readonly=role_readonly, tools=tools)
    record_engine_launch("cli", cmd)
    cwd, fwd_env = (CONTAINER_WORKSPACE, forwarded_sandbox_env(clean_env)) if container_id else (workspace, clean_env)
    argv = agent_workspace.interactive_argv(container_id, cmd, fwd_env, cwd, isolation)
    return asyncio.run(_run_cli_process_async(argv, None if container_id else workspace, None if container_id else clean_env, callback, timeout_s, isolation))


def _execute_cli(
    *, system_prompt: str, task_prompt: str, workspace: str, container_id: str | None = None,
    env: dict[str, str], artifacts_sink=None, extra_flags: list[str] | None = None,
    isolation=None, output_file: str | None = None, log_label: str = "cli",
    terminal_tool_name: str | None = None, submit_schema: dict[str, Any] | None = None, role_readonly: bool = False,
    tools: list[str] | None = None, toolchain: EngineToolchain | None = None,
) -> CliRunResult:
    t0, clean_env = time.monotonic(), sanitize_cli_env(env)
    engine_bin = _engine_bin_or_agent_failure(clean_env)
    max_turns = resolve_positive_int(clean_env, "PI_MAX_TURNS", PI_MAX_TURNS_DEFAULT)
    timeout_s = resolve_positive_int(clean_env, "PI_TIMEOUT_SECONDS", PI_TIMEOUT_SECONDS)
    callback = _make_combined_callback(_current_output_callback(), artifacts_sink)
    mcp_path, staged, mcp_servers = _stage_mcp_config(container_id, clean_env, terminal_tool_name, output_file, submit_schema, toolchain, workspace)
    try:
        result = _launch_cli(container_id=container_id, workspace=workspace, engine_bin=engine_bin, system_prompt=system_prompt, task_prompt=task_prompt, clean_env=clean_env, max_turns=max_turns, timeout_s=timeout_s, mcp_path=mcp_path, mcp_servers=mcp_servers, extra_flags=extra_flags, terminal_tool_name=terminal_tool_name, role_readonly=role_readonly, callback=callback, isolation=isolation, tools=tools)
    finally:
        _cleanup_staged_files(container_id, staged)
    if artifacts_sink is not None:
        _finalize_artifacts(artifacts_sink, result)
    logger.info("CLI subprocess[%s]: %.1fs (outcome=%s, status=%s, tokens=%d, turns=%d, tokens_per_turn=%.1f, exit=%d)", log_label, time.monotonic() - t0, "success" if result.succeeded else "failed", result.status, result.tokens, result.turns, tokens_per_turn(result.tokens, result.turns), result.returncode)
    return result


def run_cli_direct(**kwargs: Any) -> CliRunResult:
    """Run the CLI engine directly from rendered prompts without loading a YAML recipe."""
    params = dict(kwargs)
    params["env"] = params.get("env") or {}
    return _execute_cli(**params)


def run_cli(recipe_name: str, params: dict[str, Any], *, container_id: str | None, workspace: str, env: dict[str, str], **kwargs: Any) -> CliRunResult:
    """Render a role recipe and execute it on the CLI engine."""
    resolved_params, resolved_ws = _resolve_params(params, workspace, container_id)
    system, task = _render_recipe(recipe_name, {**resolved_params, "workspace": resolved_ws})
    label = kwargs.pop("log_label", None) or recipe_name
    return _execute_cli(system_prompt=system, task_prompt=task, workspace=workspace, container_id=container_id, env=env, log_label=label, **kwargs)


class CliBackend:
    """AgentBackend implementation backed by the CLI engine's `-p --output-format stream-json` mode."""

    def run(self, recipe: str, params: dict, container_id: str | None, workspace: str, env: dict, extra_flags: list[str] | None = None) -> "AgentResult":
        from factory.agent_backend import AgentResult
        res = run_cli(recipe, params, container_id=container_id, workspace=workspace, env=env, extra_flags=extra_flags)
        return AgentResult(text=res.text, succeeded=res.succeeded, tokens=res.tokens, status=res.status, raw_output=res.raw_output or res.raw_stderr, turns=res.turns)
