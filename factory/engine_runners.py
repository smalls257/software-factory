"""Per-engine runner adapters: how one dispatch call becomes one backend invocation.

Violation prevented: God Method. `agent_backend.py` held the backend protocol, the backend
singleton, the ambient switches and four engine call adapters, so every engine edit touched the
file that every dispatch reads. Each adapter here only reshapes the dispatch's keyword bag into one
backend's signature, and imports its backend lazily so a worker that never runs an engine does not load it.
"""

from __future__ import annotations

from typing import Any

from factory.engine_launch import record_engine_launch


def record_pi_launch(extra_pi_flags: list[str] | None, label: str | None) -> None:
    """pi's fixed RPC flags plus the extension, tool and skill flags this step adds."""
    record_engine_launch("pi", ["--mode", "rpc", "--no-session", *(extra_pi_flags or [])], label=label or "")


def run_role_on_cli(recipe: str, params: dict, **call: Any):
    from factory.agents.backends.cli import run_cli
    schema = call["schema"]
    submit_schema = schema.model_json_schema() if schema is not None and hasattr(schema, "model_json_schema") else None
    return run_cli(
        recipe, params, container_id=call["container_id"], workspace=call["workspace"], env=call["env"],
        artifacts_sink=call["artifacts_sink"], isolation=call["isolation"], output_file=call["output_file"],
        log_label=call["log_label"], terminal_tool_name=call["terminal_tool_name"],
        submit_schema=submit_schema, role_readonly=call["role_readonly"], tools=call["tools"],
        toolchain=call.get("toolchain"),
    )


def run_role_on_pi(recipe: str, params: dict, **call: Any):
    runner = call["pi_runner"]
    if runner is None:
        from factory.agents.backends.pi import run_pi
        runner = run_pi
    record_pi_launch(call["extra_pi_flags"], call["log_label"])
    return runner(
        recipe, params, container_id=call["container_id"], workspace=call["workspace"], env=call["env"],
        artifacts_sink=call["artifacts_sink"], extra_pi_flags=call["extra_pi_flags"],
        isolation=call["isolation"], output_file=call["output_file"], log_label=call["log_label"],
        terminal_tool_name=call["terminal_tool_name"], toolchain=call.get("toolchain"),
    )


def run_direct_on_cli(**call: Any):
    from factory.agents.backends.cli import run_cli_direct
    return run_cli_direct(
        system_prompt=call["system_prompt"], task_prompt=call["task_prompt"], workspace=call["workspace"],
        container_id=call["container_id"], env=call["env"], output_file=call["output_file"],
        artifacts_sink=call["artifacts_sink"], isolation=call["isolation"], log_label=call["log_label"],
        terminal_tool_name=call["terminal_tool_name"], submit_schema=call["submit_schema"],
        role_readonly=call["role_readonly"], tools=call["tools"], extra_flags=call["extra_pi_flags"],
        toolchain=call.get("toolchain"),
    )


def run_direct_on_pi(**call: Any):
    runner = call["pi_direct_runner"]
    if runner is None:
        from factory.agents.backends.pi import run_pi_direct
        runner = run_pi_direct
    record_pi_launch(call["extra_pi_flags"], call["log_label"])
    return runner(
        system_prompt=call["system_prompt"], task_prompt=call["task_prompt"], workspace=call["workspace"],
        container_id=call["container_id"], env=call["env"], extra_pi_flags=call["extra_pi_flags"],
        output_file=call["output_file"], artifacts_sink=call["artifacts_sink"], isolation=call["isolation"],
        log_label=call["log_label"], terminal_tool_name=call["terminal_tool_name"],
        toolchain=call.get("toolchain"), submit_contract=call.get("submit_contract"),
    )
