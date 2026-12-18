"""Script nodes: catalog-defined Python run inside the run's sandbox (contract C10).

Violation prevented: Infected Core. Running user-authored node code in the
worker process would tie node logic to the worker image and give it the
worker's credentials, so the script runs behind the sandbox exec port and a
missing sandbox is an error, never a host fallback.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid

from factory.agent_workspace import exec_in_sandbox, write_sandbox_file

logger = logging.getLogger(__name__)

SCRIPT_TIMEOUT_SECONDS = 600
STDERR_TAIL_CHARS = 2000
SUPPORTED_RUNTIMES = {"python": "python3"}


def is_script_node(config: dict) -> bool:
    """A script node declares a runtime and source and has no baked-in function_ref."""
    return bool(config.get("runtime") and config.get("source_code") and not config.get("function_ref"))


async def run_script_node(state: dict, config: dict, *, container_id: str | None) -> dict:
    """State JSON on stdin, one JSON object (the state patch) on stdout; failures become {"error": ...}."""
    node_name = config.get("node_name", "node")
    interpreter = SUPPORTED_RUNTIMES.get(config["runtime"])
    if interpreter is None:
        return {"error": f"script node {node_name!r}: unsupported runtime {config['runtime']!r}"}
    if not container_id:
        return {"error": f"script node {node_name!r} needs a sandbox; refusing to run on the worker host"}
    return await asyncio.to_thread(_run_in_sandbox, state, config["source_code"], interpreter, container_id, node_name)


def _run_in_sandbox(state: dict, source: str, interpreter: str, container_id: str, node_name: str) -> dict:
    workdir = f"/tmp/factory-script-{uuid.uuid4().hex}"
    write_sandbox_file(container_id, f"{workdir}/node.src", source)
    write_sandbox_file(container_id, f"{workdir}/state.json", json.dumps(state, default=str))
    try:
        result = exec_in_sandbox(
            container_id, ["bash", "-c", f"{interpreter} node.src < state.json"], cwd=workdir,
            timeout=SCRIPT_TIMEOUT_SECONDS,
        )
    finally:
        _remove_workdir(container_id, workdir)
    return _patch_from_result(result, node_name)


def _patch_from_result(result, node_name: str) -> dict:
    if result.returncode != 0:
        return {"error": f"script node {node_name!r} exited {result.returncode}: {(result.stderr or '')[-STDERR_TAIL_CHARS:]}"}
    try:
        patch = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        return {"error": f"script node {node_name!r} stdout is not JSON: {exc}"}
    if not isinstance(patch, dict):
        return {"error": f"script node {node_name!r} must print one JSON object, got {type(patch).__name__}"}
    return patch


def _remove_workdir(container_id: str, workdir: str) -> None:
    cleanup = exec_in_sandbox(container_id, ["rm", "-rf", workdir], cwd="/")
    if cleanup.returncode != 0:
        logger.warning("script node workdir %s not removed: %s", workdir, cleanup.stderr)
