"""A neutral tool list restricts each engine; what an engine cannot express is refused."""

from __future__ import annotations

import pytest

from factory.agents.tool_policy import UnknownToolError, engine_tool_flags


def _value(flags: list[str], flag: str) -> list[str]:
    return flags[flags.index(flag) + 1].split(",") if flag in flags else []


def test_unmapped_tool_is_refused_on_both_engines():
    for engine in ("pi", "cli"):
        with pytest.raises(UnknownToolError):
            engine_tool_flags(["telepathy"], readonly=False, engine=engine)


def test_unknown_engine_is_a_programmer_error():
    with pytest.raises(ValueError):
        engine_tool_flags(["read"], readonly=False, engine="gpu")


def test_cli_allow_list_maps_names_and_keeps_the_submit_tool():
    flags = engine_tool_flags(["read", "grep", "mcp:docs/search"], readonly=False, engine="cli")
    allowed = _value(flags, "--allowedTools")
    assert {"Read", "Grep", "mcp__docs__search", "mcp__factory_submit"} <= set(allowed)
    assert "Bash" not in allowed
    assert "--disallowedTools" not in flags


def test_cli_readonly_disallows_every_write_capable_tool():
    flags = engine_tool_flags(["read", "bash", "edit"], readonly=True, engine="cli")
    assert {"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash"} <= set(_value(flags, "--disallowedTools"))
    assert "Bash" not in _value(flags, "--allowedTools")


def test_cli_readonly_without_a_list_only_disallows():
    flags = engine_tool_flags(None, readonly=True, engine="cli")
    assert "Bash" in _value(flags, "--disallowedTools")
    assert "--allowedTools" not in flags


def test_cli_without_a_tool_list_offers_pis_default_built_ins_and_nothing_more():
    """--allowedTools only grants permission; without --tools the CLI also offered subagents and workflows."""
    assert engine_tool_flags(None, readonly=False, engine="cli") == ["--tools", "Bash,Edit,Glob,Grep,Read,Write"]


def test_cli_offers_only_the_built_ins_the_agent_names():
    flags = engine_tool_flags(["read", "grep", "mcp:docs/search"], readonly=False, engine="cli")
    assert _value(flags, "--tools") == ["Read", "Grep"]


def test_pi_passes_the_list_through():
    assert engine_tool_flags(["read", "bash"], readonly=False, engine="pi") == ["--tools", "read,bash"]


def test_pi_readonly_removes_write_tools_and_defaults_to_reading():
    assert engine_tool_flags(["read", "bash", "edit", "write"], readonly=True, engine="pi") == ["--tools", "read"]
    assert engine_tool_flags(None, readonly=True, engine="pi") == ["--tools", "read,grep,find,ls"]


def test_pi_cannot_express_web_or_mcp_tools():
    for name in ("web", "notebook", "mcp:docs/search"):
        with pytest.raises(UnknownToolError):
            engine_tool_flags([name], readonly=False, engine="pi")
