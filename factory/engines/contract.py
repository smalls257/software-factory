"""Turn an agent node config into the engine-neutral `AgentContract` (design D4).

Violation prevented: Leaky Narrative (a `pi_extension` file path standing in for a schema) and
Silent Fallback (an agent with no declared fields quietly advertising an empty submit schema, so
the model can only send `{}`). Pure over the node config: no network, no sandbox (Infected Core).

The legacy-schema table is long-lived, not a bridge: see `legacy_schemas/README.md` for why it
exists and when it is retired (R11). Its keys are path strings to files that no longer exist; a
contract naming one is normalized to a neutral contract, so the engine never tries to load a file.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from factory.engines.types import ENGINE_NAMES, AgentContract, OutputContract
from factory.result import Err, Ok, Result

AGENT_CONTRACT_NOT_NEUTRAL = "agent_contract_not_neutral"
_SCHEMA_DIR = Path(__file__).parent / "legacy_schemas"
# Keys of published, immutable agent versions (coder@4, test_writer@4, pull_request_reviewer@1,
# ticket_triager@1). The files they name were deleted in S14; only the keys and schemas live on.
_LEGACY_EXTENSION_SCHEMAS = {
    "factory/extensions/src/coder.ts": "coder",
    "factory/extensions/src/test_writer.ts": "test_writer",
    "factory/extensions/src/reviewer.ts": "reviewer",
    "factory/extensions/src/ticket_triager.ts": "ticket_triager",
}
# What a deleted extension served besides its submit tool. reviewer.ts registered get_diff and get_log,
# and pull_request_reviewer@1's prompt still tells the model to call them.
_LEGACY_EXTENSION_SERVERS = {"factory/extensions/src/reviewer.ts": ("review_git",)}


def neutral_agent_contract(node_config: dict) -> Result[AgentContract]:
    """The contract of one agent node, from its inline schema or its shipped legacy extension."""
    skills = node_config.get("skills") or {}
    environment = node_config.get("execution_environment") or {}
    match _output_contract(node_config.get("output_contract") or {}, skills.get("pi_extension")):
        case Err(error):
            return Err(error)
        case Ok(output):
            pass
    match _readonly(environment.get("readonly")):
        case Err(error):
            return Err(error)
        case Ok(readonly):
            return Ok(_contract(node_config, skills, environment, output, readonly))


def _readonly(raw: Any) -> Result[tuple[str, ...]]:
    # A bare `true` is how pins cut before folder lists spelled "the whole workspace".
    if raw is None or raw is False:
        return Ok(())
    if raw is True:
        return Ok((".",))
    if isinstance(raw, (list, tuple)) and all(isinstance(item, str) for item in raw):
        return Ok(tuple(raw))
    return Err(f"execution_environment.readonly must be a list of folders, got {raw!r}")


def _contract(node_config: dict, skills: dict, environment: dict, output: OutputContract | None,
              readonly: tuple[str, ...]) -> AgentContract:
    declared_tools = skills.get("tools") if skills.get("tools") is not None else skills.get("pi_tools")
    return AgentContract(
        name=str(node_config.get("node_name") or node_config.get("agent") or ""),
        tools=tuple(declared_tools or ()), output=output, readonly=readonly,
        unix_user=environment.get("unix_user"), max_retries=int(environment.get("max_retries", 0)),
        engines=_engines(environment.get("engines")), pi_extension=_custom_extension(skills.get("pi_extension")),
        platform_servers=_LEGACY_EXTENSION_SERVERS.get(skills.get("pi_extension") or "", ()),
    )


def _custom_extension(declared: str | None) -> str | None:
    """The extension `pi` must load, or None. A shipped legacy key is neutral: its file is gone, its schema is data."""
    if not declared or declared in _LEGACY_EXTENSION_SCHEMAS:
        return None
    return declared


def _engines(declared: Any) -> tuple | None:
    if declared is None:
        return None
    return tuple(name for name in declared if name in ENGINE_NAMES)


def _output_contract(declared: dict, pi_extension: str | None) -> Result[OutputContract | None]:
    match _schema_for(declared, pi_extension):
        case Err(error):
            return Err(error)
        case Ok(schema):
            return Ok(_output(declared, schema) if declared else None)


def _output(declared: dict, schema: dict | None) -> OutputContract:
    return OutputContract(
        submit_tool=declared.get("submit_tool", ""), output_file=declared.get("output_file", ""),
        description=declared.get("description"), schema=schema,
    )


def _schema_for(declared: dict, pi_extension: str | None) -> Result[dict | None]:
    if isinstance(declared.get("schema"), dict):
        return Ok(declared["schema"])
    if not pi_extension:
        return Ok(None)
    stem = _LEGACY_EXTENSION_SCHEMAS.get(pi_extension)
    # A custom extension is a valid contract with nothing to advertise: `pi` still loads it, and the `cli`
    # launch is what refuses it (`agent_contract_not_neutral`).
    return Ok(None if stem is None else _legacy_schema(stem))


@lru_cache(maxsize=None)
def _legacy_table_json(stem: str) -> str:
    return (_SCHEMA_DIR / f"{stem}.json").read_text()


def _legacy_schema(stem: str) -> dict:
    # Re-parsed per call so a caller mutating its copy cannot corrupt the shared table.
    return json.loads(_legacy_table_json(stem))
