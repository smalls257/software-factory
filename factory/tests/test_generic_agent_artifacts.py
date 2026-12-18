"""WP3-D: attached skills, plugins and MCP servers reach the engine as files and flags, not prompt text."""

import pytest

from factory import artifact_materializer
from factory.generic_agent_runner import run_generic_agent
from factory.tests._engine_toolchains import PI_TOOLCHAIN, RUN_TOOLCHAINS
from factory.generic_agent_setup import prepare_generic_agent
from factory.tests.test_generic_agent_setup import (  # noqa: F401  (autouse fixture comes along)
    _capture_pi, _cli_provider, _config, _no_agent_profile,
)

_ADAPTER = PI_TOOLCHAIN.mcp_adapter
_SKILL = {"name": "triage", "instructions": "SECRET-INSTRUCTIONS", "tools": ["read", "grep"],
          "files": [{"path": "SKILL.md", "content": "SECRET-INSTRUCTIONS"}]}


@pytest.fixture(autouse=True)
def _artifact_root(monkeypatch, tmp_path):
    monkeypatch.setattr(artifact_materializer.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))


def _skill_path(flags: list[str]) -> str:
    return flags[flags.index("--skill") + 1]


@pytest.mark.asyncio
async def test_pi_gets_the_skill_directory_and_the_prompt_no_longer_carries_its_text(monkeypatch, tmp_path):
    captured = _capture_pi(monkeypatch)
    config = _config(system_prompt="Base.", resolved_artifacts={"skills_docs": [_SKILL]})

    await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    assert (tmp_path / "tmp").exists()
    assert "SECRET-INSTRUCTIONS" in open(f"{_skill_path(captured['extra_pi_flags'])}/triage/SKILL.md").read()
    assert "SECRET-INSTRUCTIONS" not in captured["system_prompt"]


@pytest.mark.asyncio
async def test_skill_allowed_tools_become_the_pi_tool_restriction(monkeypatch, tmp_path):
    captured = _capture_pi(monkeypatch)
    config = _config(skills={"tools": ["read", "grep", "bash"]}, resolved_artifacts={"skills_docs": [_SKILL]})

    await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    flags = captured["extra_pi_flags"]
    assert flags[flags.index("--tools") + 1] == "read,grep"


@pytest.mark.asyncio
async def test_skill_tools_that_leave_the_agent_no_tool_fail_the_node_not_unrestrict_it(monkeypatch, tmp_path):
    captured = _capture_pi(monkeypatch)
    config = _config(skills={"tools": ["bash"]}, resolved_artifacts={"skills_docs": [_SKILL]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    assert "triage" in result["error"] and captured == {}


@pytest.mark.asyncio
async def test_a_plugin_pi_cannot_load_fails_the_node_naming_it(monkeypatch, tmp_path):
    captured = _capture_pi(monkeypatch)
    plugin = {"name": "ops", "files": [{"path": "commands/x.md", "content": "x"}]}
    config = _config(resolved_artifacts={"plugins": [plugin]})

    result = await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    assert "ops" in result["error"] and captured == {}


@pytest.mark.asyncio
async def test_mcp_servers_with_a_role_extension_pass_the_adapter_and_its_tool(monkeypatch, tmp_path):
    captured = _capture_pi(monkeypatch)
    artifacts = {"mcp_servers": [{"name": "fs", "command": "npx", "args": ["x"]}]}
    config = _config(skills={"pi_extension": "extensions/submit.ts", "tools": ["read"]}, resolved_artifacts=artifacts)

    await run_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, run_id="r1")

    flags = captured["extra_pi_flags"]
    assert _ADAPTER in flags and flags[flags.index("--tools") + 1] == "read,mcp"


def test_cli_engine_setup_carries_the_plugin_directory_flag(monkeypatch, tmp_path):
    provider, _ = _cli_provider(tmp_path, monkeypatch)
    config = _config(provider, resolved_artifacts={"skills_docs": [_SKILL]})

    setup = prepare_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, {**provider["env_vars"], "FACTORY_ENGINE": "cli", "FACTORY_ENGINE_BIN": "cli-stub-bin"})

    assert "--plugin-dir" in setup.extra_flags


def test_unsupported_plugin_parts_are_recorded_on_the_setup(monkeypatch, tmp_path):
    plugin = {"name": "ops", "files": [{"path": "skills/a/SKILL.md", "content": "a"}, {"path": "hooks/h.json", "content": "{}"}]}
    config = _config(resolved_artifacts={"plugins": [plugin]})

    setup = prepare_generic_agent({**RUN_TOOLCHAINS, "workspace": str(tmp_path)}, config, {"FACTORY_ENGINE": "pi", "PI_BASE_URL": "http://x/v1", "OPENAI_API_KEY": "k", "PI_MODEL": "m"})

    assert setup.unsupported_plugin_parts == ("ops: hooks/",)
