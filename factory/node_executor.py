"""Non-Temporal node execution engine used by the cycle walker."""

from __future__ import annotations

import asyncio
import functools
import inspect
import json
import traceback
from contextlib import nullcontext
from dataclasses import dataclass

from factory.action_secrets import with_declared_secrets, without_secrets
from factory.agents.backends.pi import (
    PIBackend,
    install_active_process_handle,
    set_output_callback as set_pi_output_callback,
)
from factory.agent_backend import get_backend, set_backend
from factory.cycle_observability import record_span_output
from factory.gate_policy import GatePolicy, apply_gate_policy_on_failure
from factory.generic_agent_runner import await_blocking_with_registration, run_generic_agent
from factory.observability import get_client, restore_trace_context
from factory.output_adapters import make_pi_output_callback
from factory.output_buffer import OutputBuffer
from factory.pipeline.graph import NodeDef
from factory.script_node import is_script_node, run_script_node
from factory.engine_launch import capture_engine_launch
from factory.node_step_support import (  # noqa: F401  (re-exported: tests and callers import them here)
    _compose_step_metadata,
    _inject_catalog_model,
    _inject_node_params,
    _inject_run_id,
    _pop_step_evidence,
)
from factory.role_usage import capture_role_usage
from factory.state import FactoryState

load_node_function = None


@dataclass(frozen=True)
class NodeRunResult:
    patch: dict
    agent_output: str | None = None
    metadata: dict | None = None
    pause: dict | None = None  # set when a nested loop stopped for a person (factory/cycle_pause.py)


def node_def_for_declared_policy(node_name: str, config: dict | None) -> NodeDef:
    """Build a NodeDef honoring a declared gate_policy, defaulting fail-closed."""
    declared = (config or {}).get("gate_policy")
    policy = GatePolicy.FAIL_CLOSED if declared is None else declared
    return NodeDef(id=node_name or "node", type="gate", gate_policy=policy)


def _call_bound(node_fn, state: FactoryState):
    res = node_fn(state)
    return asyncio.run(res) if inspect.isawaitable(res) else res


def invoke_node(node_fn, state: FactoryState, node_def: NodeDef | None = None) -> dict:
    """Call sync or async node_fn and normalize its output to a dict patch."""
    bound = lambda s: _call_bound(node_fn, s)
    result = bound(state) if node_def is None else apply_gate_policy_on_failure(bound, node_def, state)
    return result if isinstance(result, dict) else result.model_dump()


def _configure_pi_stream(buffer: OutputBuffer, chunks: list[str]) -> None:
    if type(get_backend()).__name__ not in ("PIBackend", "CliBackend"):
        set_backend(PIBackend())
    set_pi_output_callback(make_pi_output_callback(buffer, chunks))
    install_active_process_handle()


def _invoke_agent_blocking(node_fn, state: FactoryState, chunks: list[str], lf, node_def: NodeDef) -> tuple[dict, str | None]:
    patch = invoke_node(node_fn, state, node_def=node_def)
    agent_output = "".join(chunks) if chunks else None
    record_span_output(lf, patch)
    return patch, agent_output


def _resolve_node_callable(function_ref: str):
    global load_node_function
    if load_node_function is None:
        from factory.function_loader import load_node_function as loader
        load_node_function = loader
    return load_node_function(function_ref)


async def _run_function_ref_node(
    state: dict, config: dict, *, run_id: str, node_name: str, buffer: OutputBuffer, lf,
) -> tuple[dict, str | None, dict | None, bool]:
    fn = _resolve_node_callable(config["function_ref"])
    node_type = config.get("node_type", "agent")
    factory_state = _inject_run_id(
        _inject_node_params(_inject_catalog_model(FactoryState(**state), config), config), run_id,
    )
    node_def = node_def_for_declared_policy(node_name, config)
    if node_type in ("agent", "evaluator"):
        chunks: list[str] = []
        _configure_pi_stream(buffer, chunks)
        work = functools.partial(_invoke_agent_blocking, fn, factory_state, chunks, lf, node_def)
        patch, agent_output = await await_blocking_with_registration(work, run_id=run_id)
        span_recorded = True
    else:
        factory_state = await asyncio.to_thread(with_declared_secrets, factory_state, config)
        patch = without_secrets(await asyncio.to_thread(functools.partial(invoke_node, fn, factory_state, node_def)))
        agent_output = None
        span_recorded = False
    resolved_binding = factory_state.resolved_model_binding
    if isinstance(patch, dict):
        patch.pop("resolved_model_binding", None)
    return patch or {}, agent_output, resolved_binding, span_recorded


async def _run_generic_branch(
    state: dict, config: dict, *, run_id: str, buffer: OutputBuffer,
) -> tuple[dict, str | None, dict | None]:
    chunks: list[str] = []
    _configure_pi_stream(buffer, chunks)
    patch = await run_generic_agent(state, config, run_id=run_id)
    agent_output = patch.pop("agent_output", None) if isinstance(patch, dict) else None
    resolved_binding = patch.pop("resolved_model_binding", None) if isinstance(patch, dict) else None
    return patch or {}, _step_output(agent_output, patch, buffer), resolved_binding


def _step_output(agent_output: str | None, patch: dict, buffer: OutputBuffer) -> str | None:
    """An agent that only calls its submit tool streams no text; its payload is then the transcript."""
    if agent_output or not patch:
        return agent_output
    payload = json.dumps(patch, default=str, indent=2)
    buffer.write(payload + "\n", "stdout")
    return payload


async def _execute_node_branch(
    state: dict, config: dict, *, run_id: str, node_name: str, buffer: OutputBuffer, lf,
) -> tuple[dict, str | None, dict | None, bool]:
    """Pick the execution path: baked function, sandboxed script, or generic agent."""
    if config.get("function_ref"):
        return await _run_function_ref_node(state, config, run_id=run_id, node_name=node_name, buffer=buffer, lf=lf)
    if is_script_node(config):
        patch = await run_script_node(state, config, container_id=state.get("container_id"))
        return patch, None, None, False
    if config.get("node_type") in ("agent", "evaluator"):
        patch, agent_output, binding = await _run_generic_branch(state, config, run_id=run_id, buffer=buffer)
        return patch, agent_output, binding, False
    raise ValueError(f"run_cycle_node: no function_ref and node_type is {config.get('node_type', 'unknown')}")


async def run_cycle_node(
    state: dict,
    *,
    run_id: str,
    node_config: dict | None,
    execution_trust: str = "trusted",
) -> NodeRunResult:
    """Execute one graph node via function_ref, sandboxed script, or generic agent engine."""
    config = node_config or {}
    node_name = config.get("node_name", "node")
    buffer = OutputBuffer(run_id=run_id, node=node_name, cycle_number=config.get("cycle_number"))
    traceparent = state.get("otel_traceparent") if isinstance(state, dict) else None
    trace_id = state.get("trace_id") if isinstance(state, dict) else None
    session_id = state.get("session_id") if isinstance(state, dict) else None
    node_input = {"task": state.get("task", "")[:500], "attempt": state.get("attempt", 1)}

    from langfuse import propagate_attributes

    try:
        with restore_trace_context(traceparent), capture_role_usage() as usage, capture_engine_launch() as launch:
            lf = get_client()
            session_ctx = propagate_attributes(session_id=session_id) if session_id else nullcontext()
            obs = lf.start_as_current_observation(name=node_name, as_type="span", input=node_input) if lf else nullcontext()
            with session_ctx, obs:
                if execution_trust == "untrusted":
                    raise RuntimeError(f"untrusted node {node_name!r} cannot execute inline")
                patch, agent_output, binding, recorded = await _execute_node_branch(
                    state, config, run_id=run_id, node_name=node_name, buffer=buffer, lf=lf,
                )
                evidence = _pop_step_evidence(patch, usage, launch)
                if not recorded:
                    record_span_output(lf, patch)
        return NodeRunResult(
            patch=patch,
            agent_output=agent_output,
            metadata=_compose_step_metadata(binding, evidence, trace_id=trace_id),
        )
    except Exception as exc:
        buffer.write(f"\n--- ERROR ({type(exc).__name__}) ---\n{exc}\n", stream="stderr")
        buffer.write(traceback.format_exc(), stream="stderr")
        raise
    finally:
        # The flush thread lives until close(); a skipped close leaks one thread per node.
        buffer.close()
