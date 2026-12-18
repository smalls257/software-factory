"""Turns a neutral tool list into each engine's own restriction flags.

Silent Fallback guard: a tool an engine cannot express raises instead of being dropped, so an
agent never runs with more power than its definition granted. There is no default branch.
"""

from __future__ import annotations

NEUTRAL_TOOLS = ("read", "grep", "find", "ls", "bash", "edit", "write", "notebook", "web")
_WRITE_CAPABLE = frozenset({"bash", "edit", "write", "notebook"})
_PI_READONLY_DEFAULT = ["read", "grep", "find", "ls"]
# The platform's own submit tool is how an agent reports; restricting tools must not remove it.
_CLI_SUBMIT_SERVER = "mcp__factory_submit"
# The CLI has no directory-listing tool, so `ls` is served by Glob (listing a folder is globbing it);
# naming the absent LS made the allow-list drop `ls` without a word (Tier 2 caught it).
_CLI_TOOLS: dict[str, tuple[str, ...]] = {
    "read": ("Read",), "grep": ("Grep",), "find": ("Glob",), "ls": ("Glob",), "bash": ("Bash",),
    "edit": ("Edit", "MultiEdit"), "write": ("Write",), "notebook": ("NotebookEdit",),
    "web": ("WebFetch", "WebSearch"),
}
_PI_TOOLS = frozenset({"read", "grep", "find", "ls", "bash", "edit", "write"})
# Built-ins the CLI accepts in --tools, recorded from its offered tool list (v2.1.351). LS and
# MultiEdit are not among them: their work is done by Bash/Glob and Edit.
_CLI_BUILT_INS = frozenset({"Read", "Grep", "Glob", "Bash", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch"})


class UnknownToolError(ValueError):
    """The tool name has no mapping on the engine, so the restriction cannot be expressed."""


def engine_tool_flags(tools: list[str] | None, *, readonly: bool, engine: str) -> list[str]:
    """Flags that limit `engine` ("pi" or "cli") to `tools`, minus write-capable tools when readonly."""
    if engine == "pi":
        return _pi_flags(tools, readonly)
    if engine == "cli":
        return _cli_flags(tools, readonly)
    raise ValueError(f"unknown engine {engine!r}; expected 'pi' or 'cli'")


def permitted_tools(tools: list[str] | tuple[str, ...] | None, *, readonly: bool) -> tuple[str, ...]:
    """The capability names an agent keeps: its declared tools, minus writers under whole-workspace read-only.

    A read-only agent that declared nothing gets the read-only set rather than every tool, so the fact
    a launch plan reports is never wider than what the flags allow.
    """
    declared = _without_writers(list(tools or [])) if readonly else list(tools or [])
    return tuple(declared or (_PI_READONLY_DEFAULT if readonly else ()))


def _pi_flags(tools: list[str] | None, readonly: bool) -> list[str]:
    for name in tools or []:
        if name not in _PI_TOOLS:
            raise UnknownToolError(f"tool {name!r} has no mapping on the pi engine")
    kept = _without_writers(tools) if readonly else list(tools or [])
    if readonly and not tools:
        kept = list(_PI_READONLY_DEFAULT)
    return ["--tools", ",".join(kept)] if kept else []


def _cli_flags(tools: list[str] | None, readonly: bool) -> list[str]:
    allowed = [_cli_names(name) for name in (_without_writers(tools) if readonly else tools or [])]
    flags = ["--tools", ",".join(_cli_built_ins(tools, readonly))]
    if tools:
        flags += ["--allowedTools", ",".join(dict.fromkeys([*(n for names in allowed for n in names), _CLI_SUBMIT_SERVER]))]
    if readonly:
        writers = (n for name in sorted(_WRITE_CAPABLE) for n in _CLI_TOOLS[name])
        flags += ["--disallowedTools", ",".join(writers)]
    return flags


def _cli_built_ins(tools: list[str] | None, readonly: bool) -> list[str]:
    """The built-ins the CLI offers at all. --allowedTools only grants permission, so without this the
    agent was also offered subagents, workflows and skills its contract never named (D9 capability set).
    An agent that names no tools gets pi's default set, so both engines start with the same powers."""
    names = list(tools) if tools else sorted(_PI_TOOLS)
    kept = _without_writers(names) if readonly else names
    return list(dict.fromkeys(n for name in kept for n in _cli_names(name) if n in _CLI_BUILT_INS))


def _without_writers(tools: list[str] | None) -> list[str]:
    return [name for name in tools or [] if name not in _WRITE_CAPABLE]


def _cli_names(name: str) -> tuple[str, ...]:
    if name in _CLI_TOOLS:
        return _CLI_TOOLS[name]
    server, sep, tool = name.removeprefix("mcp:").partition("/")
    if name.startswith("mcp:") and sep and server and tool:
        return (f"mcp__{server}__{tool}",)
    raise UnknownToolError(f"tool {name!r} has no mapping on the cli engine")
