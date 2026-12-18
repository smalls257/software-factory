"""Agent backend abstraction and per-node engine dispatch (`PIBackend` / `CliBackend`).

The AgentBackend protocol defines the contract any agent runtime must satisfy.
`dispatch_direct_agent` runs the engine its node's env was stamped with (the pin's
`resolved_engine`); ambient switches do not change it. `dispatch_role_agent` serves the risk
scorer's recipe path and keeps the environment-based choice (`engine_from_environment`).
Each dispatch looks its runner up in a table keyed by engine id, so a new engine is a new entry.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Callable, Protocol, runtime_checkable

from factory.engine_runners import run_direct_on_cli, run_direct_on_pi, run_role_on_cli, run_role_on_pi
from factory.engines.selection import engine_from_environment, engine_of_env
from factory.engines.types import ENGINE_NAMES, EngineName



@dataclass
class AgentResult:
    """Unified result from any agent runtime."""

    text: str
    succeeded: bool
    tokens: int
    status: str
    raw_output: str
    turns: int = 0


@runtime_checkable
class AgentBackend(Protocol):
    def run(
        self,
        recipe: str,
        params: dict,
        container_id: str | None,
        workspace: str,
        env: dict,
        extra_flags: list[str] | None = None,
    ) -> AgentResult:
        ...


_backend: AgentBackend | None = None


def get_backend() -> AgentBackend:
    """Return the active agent backend (`PIBackend` by default, or `CliBackend` via FACTORY_AGENT_BACKEND=cli)."""
    global _backend
    if _backend is None:
        _backend = _backend_named(os.environ.get("FACTORY_AGENT_BACKEND", ""))
    return _backend


def _backend_named(raw: str) -> AgentBackend:
    # A stale spelling must not quietly run the other engine, so anything but the engine ids is refused.
    name = raw.strip().lower() or "pi"
    if name == "cli":
        from factory.agents.backends.cli import CliBackend
        return CliBackend()
    if name == "pi":
        from factory.agents.backends.pi import PIBackend
        return PIBackend()
    raise ValueError(f"FACTORY_AGENT_BACKEND={raw!r} is not an engine id; use one of {list(ENGINE_NAMES)}")


def set_backend(backend: AgentBackend) -> None:
    """Override the active agent backend (e.g. for testing)."""
    global _backend
    _backend = backend


def process_backend_is_cli() -> bool:
    """True when the process-global backend is the CLI one (risk scorer's ambient path)."""
    return type(get_backend()).__name__ == "CliBackend"


def should_use_cli_engine(env: dict[str, Any] | None) -> bool:
    """True when this node's env selects the CLI engine (its pin stamp; see `engine_of_env`)."""
    return engine_of_env(env) == "cli"


# One entry per engine id: adding an engine is a new entry here, not a branch in either dispatch.
_ROLE_RUNNERS: dict[EngineName, Callable] = {"cli": run_role_on_cli, "pi": run_role_on_pi}
_DIRECT_RUNNERS: dict[EngineName, Callable] = {"cli": run_direct_on_cli, "pi": run_direct_on_pi}


def dispatch_role_agent(
    recipe: str,
    params: dict[str, Any],
    *,
    container_id: str | None,
    workspace: str,
    env: dict[str, str],
    artifacts_sink: Any = None,
    extra_pi_flags: list[str] | None = None,
    isolation: Any = None,
    output_file: str | None = None,
    log_label: str | None = None,
    terminal_tool_name: str | None = None,
    schema: Any = None,
    role_readonly: bool = False,
    pi_runner: Any = None,
    tools: list[str] | None = None,
    toolchain: Any = None,
):
    """Dispatch a recipe-driven role attempt (the risk scorer's path) on the engine its env selects."""
    runner = _ROLE_RUNNERS[engine_from_environment(env, process_backend_is_cli)]
    return runner(
        recipe, params, container_id=container_id, workspace=workspace, env=env,
        artifacts_sink=artifacts_sink, extra_pi_flags=extra_pi_flags, isolation=isolation,
        output_file=output_file, log_label=log_label, terminal_tool_name=terminal_tool_name,
        schema=schema, role_readonly=role_readonly, pi_runner=pi_runner, tools=tools, toolchain=toolchain,
    )


def dispatch_direct_agent(
    *,
    system_prompt: str,
    task_prompt: str,
    workspace: str,
    container_id: str | None = None,
    env: dict[str, str] | None = None,
    extra_pi_flags: list[str] | None = None,
    output_file: str | None = None,
    artifacts_sink: Any = None,
    isolation: Any = None,
    log_label: str = "direct",
    terminal_tool_name: str | None = None,
    submit_schema: dict[str, Any] | None = None,
    role_readonly: bool = False,
    pi_direct_runner: Any = None,
    tools: list[str] | None = None,
    toolchain: Any = None,
    submit_contract: Any = None,
):
    """Dispatch a direct-prompt generic agent attempt on the engine its node env was stamped with."""
    runner = _DIRECT_RUNNERS[engine_of_env(env)]
    return runner(
        system_prompt=system_prompt, task_prompt=task_prompt, workspace=workspace,
        container_id=container_id, env=env, extra_pi_flags=extra_pi_flags, output_file=output_file,
        artifacts_sink=artifacts_sink, isolation=isolation, log_label=log_label,
        terminal_tool_name=terminal_tool_name, submit_schema=submit_schema, role_readonly=role_readonly,
        pi_direct_runner=pi_direct_runner, tools=tools, toolchain=toolchain, submit_contract=submit_contract,
    )
