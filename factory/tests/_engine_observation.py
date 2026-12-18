"""What the engine conformance suite compares, and how it compares it (design D9).

Violation prevented: Paper Tiger. A comparator that has only ever been seen to pass proves
nothing, so this module owns the one place where "the engines agree" is decided and the tests plant
divergences to watch it fail. It is also where engine-specific spellings (`Bash` vs `bash`,
`mcp__factory_submit__submit_report` vs `submit_report`) are folded back to capability names, so
the comparison never contains an engine's own vocabulary (Leaky Narrative).

Pure: no network, no engine, no clock (Infected Core).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from typing import Any, Callable, Mapping

from factory.agents.tool_policy import _CLI_TOOLS, _WRITE_CAPABLE
from factory.engines.types import ENGINE_NAMES

SUBMIT_CAPABILITY = "submit"
WRITER_CAPABILITIES = frozenset(_WRITE_CAPABLE)
# Reversed so a spelling two capabilities share (Glob serves find and ls) folds to the first, find.
_CAPABILITY_BY_SPELLING = {spelling: capability for capability, spellings in reversed(_CLI_TOOLS.items())
                           for spelling in spellings} | {capability: capability for capability in _CLI_TOOLS}
_SUBMIT_SERVER_PREFIX = "mcp__factory_submit__"
# One engine lists a folder with its own tool, the other with its find tool; both are the listing capability.
_SAME_CAPABILITY = {"ls": "find"}
def capability_of(tool_name: str, submit_tool: str) -> str:
    """Fold one engine-spelled tool name to its capability; unknown names stay visible as `other:<name>`."""
    # The bare server name is how the CLI engine's allow-list admits the submit server as a whole.
    if tool_name in (submit_tool, f"{_SUBMIT_SERVER_PREFIX}{submit_tool}", _SUBMIT_SERVER_PREFIX.rstrip("_")):
        return SUBMIT_CAPABILITY
    capability = _CAPABILITY_BY_SPELLING.get(tool_name) or f"other:{tool_name}"
    return _SAME_CAPABILITY.get(capability, capability)


def as_capabilities(neutral_tools) -> set[str]:
    """The capability set a definition's neutral tool names ask for, folded as offered tools are."""
    return {_SAME_CAPABILITY.get(name, name) for name in neutral_tools}


def capabilities_offered(tool_names: list[str], submit_tool: str) -> tuple[str, ...]:
    """The sorted, de-duplicated capability set behind the tool names an engine sent its model."""
    offered = {capability_of(name, submit_tool) for name in tool_names}
    return tuple(sorted(offered))


def spelling_for(capability: str, wire: str) -> str:
    """How the engine on `wire` spells a capability it did not offer, so a script can still ask for it.

    The scripted server must be able to request a tool the engine never listed (the "tool outside the
    agent's list" row); the Messages wire is the CLI engine's, whose spellings come from the tool table.
    """
    if wire == "messages" and capability in _CLI_TOOLS:
        return _CLI_TOOLS[capability][0]
    return capability


def resolve_tool_name(capability: str, offered: list[str], submit_tool: str, wire: str) -> str:
    """The name the engine itself uses for `capability`, falling back to its canonical spelling."""
    for name in offered:
        if capability_of(name, submit_tool) == capability:
            return name
    return spelling_for(capability, wire)


def wire_arguments(capability: str, arguments: dict, wire: str) -> dict:
    """A neutral argument dict (`path`, `old`, `new`, `content`, `command`, `url`) in the engine's own keys.

    Each engine names its tool parameters differently, and a scripted model must use the names the
    engine declared or the call is a malformed-call test instead of a behavior test.
    """
    renames = _MESSAGES_KEYS if wire == "messages" else _CHAT_KEYS
    return {renames.get(key, key): value for key, value in arguments.items()}


_CHAT_KEYS = {"old": "oldText", "new": "newText"}
_MESSAGES_KEYS = {"path": "file_path", "old": "old_string", "new": "new_string"}


def short_bash_bounds(bounds: Mapping[str, str], timeout_seconds: int = 1, ceiling_seconds: int = 5) -> dict[str, str]:
    """The platform's bash bounds with the timeout shrunk so a test need not wait 180 s.

    Keys are told apart by name because the bounds module (S8) owns them: a key naming a ceiling or
    maximum gets the ceiling, any other timeout key gets the timeout, everything else passes through.
    """
    shrunk = dict(bounds)
    for key in bounds:
        shrunk[key] = _shrunk_value(key.upper(), bounds[key], timeout_seconds, ceiling_seconds)
    return shrunk


def _shrunk_value(key: str, value: str, timeout_seconds: int, ceiling_seconds: int) -> str:
    if "TIMEOUT" not in key:
        return value
    return str(ceiling_seconds if ("MAX" in key or "CEIL" in key) else timeout_seconds)


SUBMIT_TOOL = "submit_report"
REPORT_OUTPUT_FILE = ".pi-output/report.json"
REPORT_SCHEMA = {
    "type": "object",
    "required": ["status", "summary", "files_changed"],
    "properties": {
        "status": {"type": "string", "enum": ["ok", "failed"]},
        "summary": {"type": "string", "maxLength": 2000},
        "files_changed": {"type": "array", "items": {"type": "string"}},
    },
}
AGENT_CAPABILITIES = ("read", "grep", "find", "ls", "bash", "edit", "write")
LOCKED_FOLDER = "tests/"


def conformance_agent_config(**execution_environment: Any) -> dict:
    """The one agent definition both tiers feed every engine (D9: same definition, same task)."""
    return {
        "node_name": "conformance_agent",
        "skills": {"tools": list(AGENT_CAPABILITIES)},
        "output_contract": {"submit_tool": SUBMIT_TOOL, "output_file": REPORT_OUTPUT_FILE,
                            "description": "Submit the final report of the work.", "schema": REPORT_SCHEMA},
        "execution_environment": {"readonly": [LOCKED_FOLDER], "max_retries": 0, **execution_environment},
    }


@dataclass(frozen=True)
class Observation:
    """One engine's behavior over the D9 script, reduced to values that must be equal across engines."""

    offered_capabilities: tuple[str, ...]
    bash_timeout_killed: bool
    bash_timeout_left_orphan: bool
    bash_timeout_reported: bool
    bash_output_capped: bool
    edit_applied: bool
    locked_write_removed: bool
    locked_write_undo_noted: bool
    foreign_tool_executed: bool
    invalid_submit_error_returned: bool
    invalid_submit_wrote_output: bool
    valid_submit_output: str
    second_submit_not_accepted: bool
    first_report_kept: bool
    unknown_model_attempts: int
    unknown_model_permanent: bool
    unknown_model_cause_named: bool
    transient_retried: bool
    transient_succeeded: bool


OBSERVED_FIELDS = tuple(field.name for field in fields(Observation))


def canonical_json(text: str) -> str:
    """Key-sorted compact JSON, so a byte-for-byte comparison ignores key order only."""
    return json.dumps(json.loads(text), sort_keys=True, separators=(",", ":"))


def differing_keys(per_engine: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """One line per key on which the engines' records disagree, naming each engine's value."""
    lines: list[str] = []
    for name in sorted({key for record in per_engine.values() for key in record}, key=_field_order):
        values = {engine: record.get(name) for engine, record in per_engine.items()}
        if len({json.dumps(value, sort_keys=True, default=str) for value in values.values()}) > 1:
            lines.append(f"{name}: " + ", ".join(f"{engine}={value!r}" for engine, value in values.items()))
    return lines


def _field_order(name: str) -> int:
    return OBSERVED_FIELDS.index(name) if name in OBSERVED_FIELDS else len(OBSERVED_FIELDS)


def differing_fields(observations: Mapping[str, Observation]) -> list[str]:
    """`differing_keys` over whole observations."""
    return differing_keys({engine: asdict(observation) for engine, observation in observations.items()})


def assert_engines_agree(observations: Mapping[str, Observation]) -> None:
    """Fail on any difference, printing every differing field with each engine's value."""
    lines = differing_fields(observations)
    if lines:
        raise AssertionError("engines disagree:\n  " + "\n  ".join(lines))


TIER2_OPT_IN_VAR = "FACTORY_CONFORMANCE_TIER2"
ENGINES_VAR = "FACTORY_CONFORMANCE_ENGINES"
CLI_BIN_VAR = "FACTORY_ENGINE_BIN"
_PI_BINARY = "pi"


def tier2_requested(env: Mapping[str, str]) -> bool:
    """Tier 2 launches real engines, so it runs only when asked for by name."""
    return env.get(TIER2_OPT_IN_VAR, "").strip() == "1"


def requested_engines(env: Mapping[str, str]) -> tuple[str, ...]:
    """Every engine by default; a narrower set only when `FACTORY_CONFORMANCE_ENGINES` names it (D9)."""
    named = [name.strip() for name in env.get(ENGINES_VAR, "").split(",") if name.strip()]
    unknown = [name for name in named if name not in ENGINE_NAMES]
    if unknown:
        raise ValueError(f"{ENGINES_VAR} names unknown engines {unknown}; known: {list(ENGINE_NAMES)}")
    return tuple(named) or tuple(ENGINE_NAMES)


def missing_binaries(engines: tuple[str, ...], env: Mapping[str, str], which: Callable[[str], str | None]) -> list[str]:
    """One message per requested engine whose binary cannot be found; the caller fails on any (never skips)."""
    wanted = {"pi": _PI_BINARY, "cli": env.get(CLI_BIN_VAR, "").strip()}
    problems = []
    for engine in engines:
        if not wanted[engine]:
            problems.append(f"engine {engine!r}: set {CLI_BIN_VAR} to its binary name")
        elif which(wanted[engine]) is None:
            problems.append(f"engine {engine!r}: binary {wanted[engine]!r} not found on PATH")
    return problems


def tool_result_mentions(results: list[str], *needles: str) -> bool:
    """True when any model-visible tool result contains any needle, ignoring case."""
    haystack = " ".join(results).lower()
    return any(needle.lower() in haystack for needle in needles)


def value_carried_by(config: Any, expected: Any) -> bool:
    """True when `expected` appears anywhere in `config`, directly or as a JSON-encoded string.

    The submit server's staged config may carry the schema as a nested object or as the JSON string
    an environment variable needs; the contract only cares that the value arrives unchanged.
    """
    if config == expected:
        return True
    if isinstance(config, str):
        return _json_string_equals(config, expected)
    children = config.values() if isinstance(config, dict) else config if isinstance(config, (list, tuple)) else ()
    return any(value_carried_by(child, expected) for child in children)


def _json_string_equals(text: str, expected: Any) -> bool:
    try:
        return json.loads(text) == expected
    except ValueError:
        return False
