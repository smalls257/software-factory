"""The one way a role's submit server reaches a sandbox, for either engine (design D5).

Violations prevented: Distributed Monolith (each backend hand-assembling its own server entry and
env, so the two drift) and Silent Fallback (an agent with no declared schema advertising
`properties: {}`, which looped a live run for 50 turns because the model could only send `{}`).
A contract without a schema, or with one the server cannot enforce, is an `Err` before any sandbox
is touched. Importing this module reads files and builds dicts only; writing goes through a
caller-supplied function so the backends keep their own transports (Buffer).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from factory.engines.types import AgentContract, EngineToolchain, OutputContract
from factory.result import Err, Ok, Result

SUBMIT_SERVER_SOURCE = Path(__file__).resolve().parents[1] / "mcp_servers" / "role_submit_mcp.py"
SUBMIT_SERVER_NAME = "factory_submit"
_STAGING_DIR = ".factory-submit"

WriteFile = Callable[[str, str], None]


@dataclass(frozen=True)
class StagedSubmit:
    """What a backend registers with its engine, and what it must delete afterwards."""

    server: dict
    script_path: str


def scratch_toolchain() -> EngineToolchain:
    """Stand-in for a run that has no manifest toolchain yet: the OS scratch dir exists everywhere."""
    scratch = tempfile.gettempdir()
    return EngineToolchain(version="scratch", home=scratch, artifact_root=scratch)


def submit_server_config(contract: AgentContract, toolchain: EngineToolchain) -> dict:
    """Server entry, script destination and script text for `contract`'s submit tool."""
    output = contract.output
    if output is None or output.schema is None:
        raise ValueError(f"agent {contract.name!r} has no output schema to enforce; refuse it with refuse_submit_contract first")
    script_path = _script_path(output, toolchain)
    return {
        "script_path": script_path, "script_source": SUBMIT_SERVER_SOURCE.read_text(encoding="utf-8"),
        "server": {"type": "stdio", "command": "python3", "args": [script_path], "env": _server_env(output)},
    }


def refuse_submit_contract(output: OutputContract | None) -> Result[OutputContract]:
    """The contract itself, or the reason no sandbox should be prepared for it."""
    if output is None or not output.submit_tool or not output.output_file:
        return Err("the agent declares no submit tool and output file")
    if not isinstance(output.schema, dict) or not output.schema.get("properties"):
        return Err(f"submit tool {output.submit_tool!r} has no declared fields: the model could only send an empty report")
    if refused := _server_module().unsupported_keywords(dict(output.schema)):
        return Err(f"submit tool {output.submit_tool!r} schema uses keywords the submit server cannot enforce: {'; '.join(refused)}")
    return Ok(output)


def stage_submit_server(
    output: OutputContract | None, toolchain: EngineToolchain, write_file: WriteFile, *, local_python: str | None = None,
) -> Result[StagedSubmit]:
    """Write the server into the sandbox and return its engine entry; `local_python` names the host interpreter when no sandbox exists."""
    match refuse_submit_contract(output):
        case Err(error):
            return Err(error)
        case Ok(accepted):
            config = submit_server_config(AgentContract(accepted.submit_tool, (), accepted), toolchain)
    write_file(config["script_path"], config["script_source"])
    server = {**config["server"], "command": local_python or config["server"]["command"]}
    return Ok(StagedSubmit(server=server, script_path=config["script_path"]))


def _script_path(output: OutputContract, toolchain: EngineToolchain) -> str:
    # Keyed by output file so two roles sharing one sandbox home never overwrite each other's server.
    key = hashlib.sha256(output.output_file.encode()).hexdigest()[:10]
    return f"{toolchain.home.rstrip('/')}/{_STAGING_DIR}/role_submit_mcp_{key}.py"


def _server_env(output: OutputContract) -> dict[str, str]:
    env = {
        "FACTORY_SUBMIT_TOOL_NAME": output.submit_tool, "FACTORY_SUBMIT_SCHEMA_JSON": json.dumps(dict(output.schema or {})),
        "FACTORY_OUTPUT_FILE": output.output_file,
    }
    return {**env, "FACTORY_SUBMIT_DESCRIPTION": output.description} if output.description else env


@lru_cache(maxsize=None)
def _server_module():
    # Loaded by path: the server is a standalone script, deliberately outside any importable package.
    spec = importlib.util.spec_from_file_location("factory_role_submit_mcp", SUBMIT_SERVER_SOURCE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # the server's dataclasses resolve their module through sys.modules
    spec.loader.exec_module(module)
    return module
