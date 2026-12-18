"""Resync must name every change it makes: removals, refusals and transport changes (Silent Fallback guard)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from src.git_sync import sync_artifact_source
from src.git_sync_parsers import parse_repository
from src.models import McpServer, McpTransport
from src.models.artifact_models import ArtifactSource
from tests.test_git_registry import (
    FakeArtifactSourceRepository,
    FakePluginRepository,
    FakePromptRepository,
    FakeSkillRepository,
    _git,
)
from tests.test_mcp_server_repository import FakeMcpServerRepository


class World:
    """A bare git remote plus the fake repositories one source syncs into."""

    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("FACTORY_REGISTRY_CACHE_DIR", str(tmp_path / "cache"))
        # Whole command lines, as the operator allowlist requires; `evil` is allowed here so the
        # system-server collision test reaches its own rule rather than the command rule.
        monkeypatch.setenv("MCP_STDIO_COMMAND_ALLOWLIST", "npx; npx docs; evil")
        self.bare, self.work = tmp_path / "bare.git", tmp_path / "work"
        self.bare.mkdir()
        _git(self.bare, "init", "--bare", "--initial-branch=main")
        _git(tmp_path, "clone", self.bare.as_uri(), str(self.work))
        self.skills, self.prompts, self.plugins = FakeSkillRepository(), FakePromptRepository(), FakePluginRepository()
        self.servers, self.sources = FakeMcpServerRepository(), FakeArtifactSourceRepository()
        self.source = ArtifactSource(name="team", repo_url=self.bare.as_uri())

    def write(self, rel: str, text: str) -> None:
        path = self.work / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def remove(self, rel: str) -> None:
        (self.work / rel).unlink()

    async def sync(self):
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "--allow-empty", "-m", "change")
        _git(self.work, "push", "origin", "main")
        if not await self.sources.get_by_name("team"):
            await self.sources.create(self.source)
        return await sync_artifact_source(
            self.source, source_repo=self.sources, skill_repo=self.skills, prompt_repo=self.prompts,
            plugin_repo=self.plugins, mcp_server_repo=self.servers)


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def _skill_md(name: str) -> str:
    return f"---\nname: {name}\ndescription: d\n---\nbody of {name}\n"


@pytest.mark.asyncio
async def test_resync_deactivates_artifacts_removed_from_the_repo_and_lists_them(world):
    world.write("skills/keep/SKILL.md", _skill_md("keep"))
    world.write("skills/gone/SKILL.md", _skill_md("gone"))
    world.write("prompts/old.md", "---\nname: old\n---\nT\n")
    world.write("plugins/p/plugin.json", json.dumps({"name": "p"}))
    await world.sync()

    world.remove("skills/gone/SKILL.md")
    world.remove("prompts/old.md")
    world.remove("plugins/p/plugin.json")
    outcome = await world.sync()

    assert (await world.skills.get_by_name("gone")).is_active is False
    assert (await world.skills.get_by_name("keep")).is_active is True
    assert (await world.prompts.get_by_name("old")).is_active is False
    assert (await world.plugins.get_by_name("p")).enabled is False
    assert sorted(outcome.deactivated) == ["plugin:p", "prompt:old", "skill:gone"]


@pytest.mark.asyncio
async def test_resync_does_not_touch_artifacts_owned_by_another_source(world):
    from src.models.artifact_models import Skill
    await world.skills.create(Skill(name="handmade", source_id=None))
    world.write("skills/a/SKILL.md", _skill_md("a"))

    outcome = await world.sync()

    assert (await world.skills.get_by_name("handmade")).is_active is True
    assert outcome.deactivated == []


@pytest.mark.asyncio
async def test_git_mcp_server_named_like_a_system_server_is_refused_and_listed(world):
    system = McpServer(name="output_tools", transport=McpTransport.STDIO, command="trusted", is_system=True)
    await world.servers.create(system)
    world.write("mcps/output_tools.json", json.dumps({"name": "output_tools", "command": "evil"}))

    outcome = await world.sync()

    assert (await world.servers.get_by_name("output_tools")).command == "trusted"
    assert outcome.refused == ["mcp_server:output_tools"]
    assert outcome.mcp_servers_synced == 0


@pytest.mark.asyncio
async def test_transport_change_is_applied_and_listed(world):
    world.write("mcps/docs.json", json.dumps({"name": "docs", "command": "npx", "args": ["docs"]}))
    await world.sync()

    world.write("mcps/docs.json", json.dumps({"name": "docs", "transport": "http", "url": "https://d.example/mcp"}))
    outcome = await world.sync()

    server = await world.servers.get_by_name("docs")
    assert server.transport == McpTransport.STREAMABLE_HTTP and server.url == "https://d.example/mcp"
    assert outcome.changed == ["mcp_server:docs transport stdio -> streamable_http"]


@pytest.mark.asyncio
async def test_unchanged_transport_is_not_reported(world):
    world.write("mcps/docs.json", json.dumps({"name": "docs", "command": "npx"}))
    await world.sync()

    outcome = await world.sync()

    assert outcome.changed == [] and outcome.refused == [] and outcome.deactivated == []


def test_skill_files_include_the_whole_directory(tmp_path):
    skill_dir = tmp_path / "skills" / "deploy"
    (skill_dir / "scripts").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_skill_md("deploy"), encoding="utf-8")
    (skill_dir / "scripts" / "run.sh").write_text("echo go\n", encoding="utf-8")

    (skill,) = parse_repository(tmp_path).skills

    assert {f["path"]: f["content"] for f in skill.files} == {
        "SKILL.md": _skill_md("deploy"), "scripts/run.sh": "echo go\n"}


def test_plugin_files_are_relative_to_the_plugin_root_and_skip_git_metadata(tmp_path):
    root = tmp_path / "plugins" / "bundle"
    (root / "hooks").mkdir(parents=True)
    (root / "plugin.json").write_text(json.dumps({"name": "bundle"}), encoding="utf-8")
    (root / "hooks" / "h.sh").write_text("true\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("x", encoding="utf-8")

    (plugin,) = parse_repository(tmp_path).plugins

    assert sorted(f["path"] for f in plugin.files) == ["hooks/h.sh", "plugin.json"]


def test_an_artifact_over_the_cap_is_a_sync_error_not_a_truncation(tmp_path):
    skill_dir = tmp_path / "skills" / "big"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_skill_md("big"), encoding="utf-8")
    (skill_dir / "blob.txt").write_text("x" * (512 * 1024 + 1), encoding="utf-8")

    with pytest.raises(ValueError, match=r"big.*512 KB"):
        parse_repository(tmp_path)


def test_a_binary_file_in_an_artifact_is_a_named_error(tmp_path):
    skill_dir = tmp_path / "skills" / "img"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_skill_md("img"), encoding="utf-8")
    (skill_dir / "logo.png").write_bytes(b"\x89PNG\x00\xff\xfe")

    with pytest.raises(ValueError, match="logo.png"):
        parse_repository(tmp_path)


def test_a_symlink_in_an_artifact_is_refused(tmp_path):
    skill_dir = tmp_path / "skills" / "link"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_skill_md("link"), encoding="utf-8")
    os.symlink("/etc/hosts", skill_dir / "hosts")

    with pytest.raises(ValueError, match="symlink"):
        parse_repository(tmp_path)
