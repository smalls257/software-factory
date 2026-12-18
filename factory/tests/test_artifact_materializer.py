"""WP3-D: attached skills and plugins become files the engine loads, outside the customer's repo."""

import subprocess
from pathlib import Path

import pytest

from factory import artifact_materializer as am
from factory.agents.tool_policy import UnknownToolError
from factory.tests._engine_toolchains import PI_TOOLCHAIN
from factory.tests._git_workspace import make_git_workspace


class FakeSandboxPort:
    """Records every write the way the sandbox port would receive it."""

    def __init__(self, monkeypatch):
        self.files: dict[str, str] = {}
        monkeypatch.setattr(am.agent_workspace, "write_sandbox_file",
                            lambda container_id, path, content: self.files.__setitem__(path, content))


def _skill(name="triage", **extra) -> dict:
    files = [{"path": "SKILL.md", "content": "# Triage\nlook"}, {"path": "scripts/run.sh", "content": "echo hi"}]
    return {"name": name, "files": files, **extra}


def _plugin(name="ops", files=None, manifest=None) -> dict:
    return {"name": name, "manifest": manifest or {}, "files": files or []}


def test_skill_with_two_files_exists_at_the_pi_skill_path_inside_the_sandbox(monkeypatch):
    port = FakeSandboxPort(monkeypatch)

    result = am.materialize_artifacts({"skills_docs": [_skill()]}, engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN)

    root = result.flags[result.flags.index("--skill") + 1]
    assert port.files[f"{root}/triage/SKILL.md"] == "# Triage\nlook"
    assert port.files[f"{root}/triage/scripts/run.sh"] == "echo hi"
    assert root.startswith(f"{PI_TOOLCHAIN.artifact_root}/")


def test_skill_for_the_cli_engine_is_written_into_a_per_run_plugin_dir(monkeypatch):
    port = FakeSandboxPort(monkeypatch)

    result = am.materialize_artifacts({"skills_docs": [_skill()]}, engine="cli", container_id=None, toolchain=PI_TOOLCHAIN)

    plugin_dir = result.flags[result.flags.index("--plugin-dir") + 1]
    assert port.files[f"{plugin_dir}/skills/triage/SKILL.md"] == "# Triage\nlook"
    assert f"{plugin_dir}/.claude-plugin/plugin.json" in port.files


def test_a_skill_with_no_files_writes_nothing_and_adds_no_flags(monkeypatch):
    port = FakeSandboxPort(monkeypatch)

    result = am.materialize_artifacts({"skills_docs": [{"name": "old", "files": []}]}, engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN)

    assert port.files == {} and result.flags == []


@pytest.mark.parametrize("bad", ["../escape.md", "/etc/passwd", "a/../../b", "", "a\\b"])
def test_a_file_path_that_escapes_its_directory_is_refused_before_any_write(monkeypatch, bad):
    port = FakeSandboxPort(monkeypatch)
    skill = _skill(files=[{"path": "SKILL.md", "content": "x"}, {"path": bad, "content": "evil"}])

    with pytest.raises(am.ArtifactMaterializationError, match="triage"):
        am.materialize_artifacts({"skills_docs": [skill]}, engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN)

    assert port.files == {}


def test_a_skill_name_that_is_not_a_plain_directory_name_is_refused(monkeypatch):
    FakeSandboxPort(monkeypatch)

    with pytest.raises(am.ArtifactMaterializationError, match="name"):
        am.materialize_artifacts({"skills_docs": [_skill(name="../x")]}, engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN)


def test_plugin_bundled_skills_load_on_pi_and_unsupported_parts_are_returned(monkeypatch):
    port = FakeSandboxPort(monkeypatch)
    plugin = _plugin(files=[{"path": "skills/audit/SKILL.md", "content": "audit"},
                            {"path": "commands/deploy.md", "content": "x"}, {"path": "hooks/h.json", "content": "{}"}])

    result = am.materialize_artifacts({"plugins": [plugin]}, engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN)

    skills_root = result.flags[result.flags.index("--skill") + 1]
    assert port.files[f"{skills_root}/audit/SKILL.md"] == "audit"
    assert result.unsupported_plugin_parts == ["ops: commands/", "ops: hooks/"]


def test_plugin_with_only_mcp_servers_is_loadable_on_pi_through_the_mcp_config(monkeypatch):
    FakeSandboxPort(monkeypatch)
    plugin = _plugin(files=[{"path": "README.md", "content": "x"}], manifest={"mcpServers": {"cw": {"command": "uvx"}}})

    result = am.materialize_artifacts({"plugins": [plugin]}, engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN)

    assert result.flags == []


def test_plugin_with_nothing_pi_can_load_raises_naming_the_plugin(monkeypatch):
    FakeSandboxPort(monkeypatch)
    plugin = _plugin(files=[{"path": "commands/deploy.md", "content": "x"}])

    with pytest.raises(am.ArtifactMaterializationError, match="ops"):
        am.materialize_artifacts({"plugins": [plugin]}, engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN)


def test_plugin_on_the_cli_engine_gets_the_plugin_directory_flag(monkeypatch):
    port = FakeSandboxPort(monkeypatch)
    plugin = _plugin(files=[{"path": "commands/deploy.md", "content": "x"}], manifest={"name": "ops"})

    result = am.materialize_artifacts({"plugins": [plugin]}, engine="cli", container_id=None, toolchain=PI_TOOLCHAIN)

    plugin_dir = result.flags[result.flags.index("--plugin-dir") + 1]
    assert port.files[f"{plugin_dir}/commands/deploy.md"] == "x"
    assert result.unsupported_plugin_parts == []


def test_skill_tools_intersect_with_the_agents_tool_list():
    skills = [{"name": "a", "tools": ["read", "grep"]}, {"name": "b", "tools": ["grep", "bash"]}]

    assert am.restrict_tools(["read", "grep", "bash"], skills) == ["grep"]


def test_skill_tools_become_the_restriction_when_the_agent_declares_none():
    assert am.restrict_tools(None, [{"name": "a", "tools": ["Read", "grep"]}]) == ["read", "grep"]


def test_a_skill_without_tools_leaves_the_agents_list_alone():
    assert am.restrict_tools(["read"], [{"name": "a", "tools": []}]) == ["read"]
    assert am.restrict_tools(None, [{"name": "a"}]) is None


def test_an_empty_intersection_raises_instead_of_meaning_unrestricted():
    with pytest.raises(am.ArtifactMaterializationError, match="a"):
        am.restrict_tools(["read"], [{"name": "a", "tools": ["bash"]}])


def test_the_materialization_error_routes_as_an_agent_failure():
    assert issubclass(am.ArtifactMaterializationError, UnknownToolError)


def test_local_files_never_land_in_the_repo_so_git_add_all_cannot_publish_them(tmp_path, monkeypatch):
    workspace = make_git_workspace(tmp_path, monkeypatch)
    monkeypatch.setattr(am.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))

    result = am.materialize_artifacts({"skills_docs": [_skill()]}, engine="pi", container_id=None, toolchain=PI_TOOLCHAIN)

    root = Path(result.flags[result.flags.index("--skill") + 1])
    assert (root / "triage" / "SKILL.md").read_text() == "# Triage\nlook"
    assert workspace not in root.parents
    subprocess.run(["git", "add", "-A"], cwd=workspace, check=True)
    staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=workspace, capture_output=True, text=True)
    assert staged.stdout == ""


def test_sandbox_files_live_outside_the_workspace_checkout(monkeypatch):
    port = FakeSandboxPort(monkeypatch)

    am.materialize_artifacts({"skills_docs": [_skill()], "plugins": [_plugin(files=[{"path": "skills/s/SKILL.md", "content": "x"}])]},
                             engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN)

    assert port.files and not any(p.startswith("/workspace/repo") for p in port.files)


def test_the_same_artifacts_materialize_to_the_same_directory(monkeypatch):
    FakeSandboxPort(monkeypatch)
    resolved = {"skills_docs": [_skill()]}

    first = am.materialize_artifacts(resolved, engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN)

    assert am.materialize_artifacts(resolved, engine="pi", container_id="c1", toolchain=PI_TOOLCHAIN) == first
