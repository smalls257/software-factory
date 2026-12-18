"""Runs scripts/lint_library_names.py as a subprocess on temporary folders."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

LINTER = Path(__file__).resolve().parents[1] / "lint_library_names.py"
GOOD_DESCRIPTION = "Opens a pull request. Use when a branch is pushed. Do not use to merge."


def _write_action(directory: Path, name: str, **overrides: object) -> None:
    manifest = {"name": name, "title": "Open pull request", "description": GOOD_DESCRIPTION, "writes": []}
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{name}.json").write_text(json.dumps({**manifest, **overrides}), encoding="utf-8")


def _lint(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(LINTER), *args], capture_output=True, text=True, check=False)


def test_clean_set_exits_zero(tmp_path: Path) -> None:
    _write_action(tmp_path, "open_pull_request")
    result = _lint("--actions", str(tmp_path))
    assert (result.returncode, result.stdout) == (0, "")


def test_bad_manifest_exits_one_and_names_it(tmp_path: Path) -> None:
    _write_action(tmp_path, "open_pull_request")
    _write_action(tmp_path, "pw_test_node_17844")
    result = _lint("--actions", str(tmp_path))
    assert result.returncode == 1
    assert "N3 action pw_test_node_17844" in result.stdout


def test_empty_folder_exits_one_with_nothing_to_lint(tmp_path: Path) -> None:
    result = _lint("--actions", str(tmp_path))
    assert result.returncode == 1
    assert "nothing to lint" in result.stderr


def test_retired_name_is_rejected(tmp_path: Path) -> None:
    _write_action(tmp_path, "gate_python")
    assert "N8 action gate_python" in _lint("--actions", str(tmp_path)).stdout


def test_kit_agents_skills_and_prompts_are_linted(tmp_path: Path) -> None:
    kit = tmp_path / "kit"
    (kit / "agents").mkdir(parents=True)
    (kit / "agents" / "coder.json").write_text(json.dumps(
        {"name": "coder", "title": "Coder", "description": GOOD_DESCRIPTION}), encoding="utf-8")
    skill = kit / "skills" / "Bad_Skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\nname: Bad_Skill\ndescription: {GOOD_DESCRIPTION}\n---\n", encoding="utf-8")
    actions = tmp_path / "actions"
    _write_action(actions, "open_pull_request")
    result = _lint("--actions", str(actions), "--kit", str(kit))
    assert result.returncode == 1
    assert "N1 skill Bad_Skill" in result.stdout
    assert "agent coder" not in result.stdout


def test_missing_kit_folder_fails_even_when_the_actions_are_clean(tmp_path: Path) -> None:
    _write_action(tmp_path, "open_pull_request")
    result = _lint("--actions", str(tmp_path), "--kit", str(tmp_path / "typo"))
    assert result.returncode == 1
    assert "nothing to lint" in result.stderr


def test_loop_with_a_weak_description_is_rejected(tmp_path: Path) -> None:
    _write_action(tmp_path / "actions", "open_pull_request")
    _write_action(tmp_path / "kit" / "loops", "build_feature", title="Build feature", description="Builds it.")
    result = _lint("--actions", str(tmp_path / "actions"), "--kit", str(tmp_path / "kit"))
    assert "N7 loop build_feature" in result.stdout
