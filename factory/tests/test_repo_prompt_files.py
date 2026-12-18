"""The repo's AGENTS.md and POLICIES.md reach the prompt wherever the clone lives."""

from __future__ import annotations

import subprocess
from unittest.mock import patch

import pytest

from factory.agent_report import render_system_prompt
from factory.repo_prompt_files import load_agents_md, load_policies

_MODULE = "factory.repo_prompt_files"


def _sandbox_holding(files: dict[str, str]):
    """A sandbox whose clone holds `files`; only find and the read script are answered."""
    def run(cmd, cwd, container_id=None, timeout=None):
        if cmd[0] == "find":
            listed = "".join(f"./{rel}\n" for rel in files if rel.endswith("AGENTS.md"))
            return subprocess.CompletedProcess(cmd, 0, listed, "")
        rel = cmd[-1]
        return subprocess.CompletedProcess(cmd, 0, files[rel], "") if rel in files \
            else subprocess.CompletedProcess(cmd, 3, "", "")
    return patch(f"{_MODULE}.run_in_sandbox", side_effect=run)


def test_a_codespace_repos_instructions_are_read_in_the_sandbox():
    files = {"AGENTS.md": "root rules", "api/AGENTS.md": "api rules", "POLICIES.md": "no secrets"}
    with _sandbox_holding(files):
        agents_md = load_agents_md("/not/on/worker", "cs-1")
        policies = load_policies("/not/on/worker", "cs-1")
    assert agents_md.index("### AGENTS.md") < agents_md.index("### api/AGENTS.md")
    assert "api rules" in agents_md
    assert policies == "no secrets"


def test_a_repo_without_policies_gives_empty_text():
    with _sandbox_holding({}):
        assert load_policies("/w", "cs-1") == ""
        assert load_agents_md("/w", "cs-1") == ""


def test_a_failed_sandbox_read_raises_instead_of_dropping_the_instructions():
    broken = subprocess.CompletedProcess([], 255, "", "connection closed")
    with patch(f"{_MODULE}.run_in_sandbox", return_value=broken), pytest.raises(RuntimeError, match="connection closed"):
        load_policies("/w", "cs-1")


def test_without_a_sandbox_the_workers_clone_is_read(tmp_path):
    (tmp_path / "AGENTS.md").write_text("root rules")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "AGENTS.md").write_text("vendored")
    (tmp_path / "POLICIES.md").write_text("no secrets")
    assert "root rules" in load_agents_md(str(tmp_path), None)
    assert "vendored" not in load_agents_md(str(tmp_path), None)
    assert load_policies(str(tmp_path), None) == "no secrets"


def test_the_rendered_prompt_carries_a_codespace_repos_instructions():
    state = {"workspace": "/not/on/worker", "container_id": "cs-1", "task": "t"}
    with _sandbox_holding({"AGENTS.md": "root rules", "POLICIES.md": "no secrets"}):
        prompt = render_system_prompt("{{ agents_md }}|{{ policies }}", state)
    assert "root rules" in prompt and "no secrets" in prompt
