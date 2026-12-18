"""Tests for the replay CLI.

Running a role and then replaying it should:
- Not raise.
- Produce identical rendered prompts (same Jinja expansion for same params).
- Raise FileNotFoundError for nonexistent task IDs.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from factory.tests.fake_model.server import ScriptedResponseServer, text_response

_PI_AVAILABLE = shutil.which("pi") is not None

pytestmark = [
    pytest.mark.skipif(
        not _PI_AVAILABLE,
        reason="PI coding agent not installed — install with: npm i -g @mariozechner/pi-coding-agent",
    ),
    # Drives a real `pi` subprocess — must fail fast, not hang undetected
    # (see task #28 / test_role_runner_integration.py for the same rationale).
    pytest.mark.timeout(60),
]


def _approve_json() -> str:
    return json.dumps({
        "summary": "No violations.",
        "policies_checked": ["SEC01"],
        "files_reviewed": ["src/app.py"],
        "findings": [],
    })


def _run_original(
    tmp_path: Path,
    tiny_repo: Path,
    fake_model_server: ScriptedResponseServer,
    task_id: str,
) -> None:
    from factory.scripts.run_role import run_role
    task_path = Path(__file__).parent / "fixtures" / "tasks" / "review_simple.json"
    fake_model_server.set_responses([text_response(_approve_json())])
    run_role(
        str(task_path),
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
        task_id=task_id,
        artifacts_base_dir=str(tmp_path),
    )


# ── Smoke tests ───────────────────────────────────────────────────────────────

@pytest.mark.integration
def test_replay_returns_result_dict(tmp_path, tiny_repo, fake_model_server):
    """replay() returns the same result dict shape as run_role()."""
    from factory.scripts.replay import replay

    _run_original(tmp_path, tiny_repo, fake_model_server, "replay-smoke")
    fake_model_server.set_responses([text_response(_approve_json())])

    result = replay(
        "replay-smoke",
        artifacts_dir=str(tmp_path),
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
    )

    assert isinstance(result, dict)
    assert "succeeded" in result
    assert "status" in result
    assert "returncode" in result


@pytest.mark.integration
def test_replay_succeeds_with_valid_artifacts(tmp_path, tiny_repo, fake_model_server):
    from factory.scripts.replay import replay

    _run_original(tmp_path, tiny_repo, fake_model_server, "replay-success")
    fake_model_server.set_responses([text_response(_approve_json())])

    result = replay(
        "replay-success",
        artifacts_dir=str(tmp_path),
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
    )

    assert result["succeeded"] is True


# ── Identical rendered inputs ─────────────────────────────────────────────────

@pytest.mark.integration
def test_replay_produces_identical_rendered_prompts(tmp_path, tiny_repo, fake_model_server):
    """Replaying an artifact dir re-renders identical system and task prompts."""
    from factory.scripts.replay import replay

    _run_original(tmp_path, tiny_repo, fake_model_server, "replay-diff-orig")

    fake_model_server.set_responses([text_response(_approve_json())])
    replay(
        "replay-diff-orig",
        artifacts_dir=str(tmp_path),
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
        out_task_id="replay-diff-replay",
    )

    orig_system = (tmp_path / "replay-diff-orig" / "rendered" / "system.md").read_text()
    replay_system = (tmp_path / "replay-diff-replay" / "rendered" / "system.md").read_text()
    assert orig_system == replay_system

    orig_task = (tmp_path / "replay-diff-orig" / "rendered" / "task.md").read_text()
    replay_task = (tmp_path / "replay-diff-replay" / "rendered" / "task.md").read_text()
    assert orig_task == replay_task


# ── Error cases ───────────────────────────────────────────────────────────────

def test_replay_missing_task_id_raises(tmp_path):
    """Replaying a nonexistent task_id raises FileNotFoundError."""
    from factory.scripts.replay import replay
    with pytest.raises(FileNotFoundError, match="no-such-task"):
        replay("no-such-task", artifacts_dir=str(tmp_path))


@pytest.mark.integration
def test_replay_leaves_no_temp_task_json(tmp_path, tiny_repo, fake_model_server):
    """The _replay_task.json scratch file is cleaned up after replay."""
    from factory.scripts.replay import replay

    _run_original(tmp_path, tiny_repo, fake_model_server, "replay-cleanup")
    fake_model_server.set_responses([text_response(_approve_json())])

    replay(
        "replay-cleanup",
        artifacts_dir=str(tmp_path),
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
    )

    assert not (tmp_path / "replay-cleanup" / "_replay_task.json").exists()
