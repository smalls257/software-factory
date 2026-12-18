"""Integration tests for ArtifactsSink wired through run_role.

Requires PI on PATH (skipped otherwise). These tests verify that run_pi
writes provenance to disk in the expected layout when given a task_id.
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
    pytest.mark.usefixtures("agent_users_available"),
    # Drives a real `pi` subprocess — must fail fast, not hang undetected
    # (see task #28 / test_role_runner_integration.py for the same rationale).
    pytest.mark.timeout(60),
]


def _approve_json() -> str:
    return json.dumps({
        "summary": "No violations found.",
        "policies_checked": ["SEC01"],
        "files_reviewed": ["src/app.py"],
        "findings": [],
    })


def _run_with_sink(
    tmp_path: Path,
    tiny_repo: Path,
    fake_model_server: ScriptedResponseServer,
    task_id: str,
) -> dict:
    from factory.scripts.run_role import run_role
    task_path = Path(__file__).parent / "fixtures" / "tasks" / "review_simple.json"
    return run_role(
        str(task_path),
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
        task_id=task_id,
        artifacts_base_dir=str(tmp_path),
    )


# ── Layout tests ──────────────────────────────────────────────────────────────

@pytest.mark.integration
def test_artifact_directory_created(tmp_path, tiny_repo, fake_model_server):
    fake_model_server.set_responses([text_response(_approve_json())])
    _run_with_sink(tmp_path, tiny_repo, fake_model_server, "layout-test")
    assert (tmp_path / "layout-test").is_dir()


@pytest.mark.integration
def test_pre_run_files_exist(tmp_path, tiny_repo, fake_model_server):
    """meta.json and rendered/ are written before PI starts — crash-safe."""
    fake_model_server.set_responses([text_response(_approve_json())])
    _run_with_sink(tmp_path, tiny_repo, fake_model_server, "pre-run-test")
    root = tmp_path / "pre-run-test"
    assert (root / "meta.json").exists()
    assert (root / "rendered" / "system.md").exists()
    assert (root / "rendered" / "task.md").exists()


@pytest.mark.integration
def test_during_run_events_written(tmp_path, tiny_repo, fake_model_server):
    fake_model_server.set_responses([text_response(_approve_json())])
    _run_with_sink(tmp_path, tiny_repo, fake_model_server, "events-test")
    events = tmp_path / "events-test" / "stream" / "pi_events.jsonl"
    assert events.exists()
    lines = events.read_text().strip().splitlines()
    assert len(lines) > 0
    json.loads(lines[0])  # Must be valid JSONL.


@pytest.mark.integration
def test_post_run_outputs_written(tmp_path, tiny_repo, fake_model_server):
    fake_model_server.set_responses([text_response(_approve_json())])
    _run_with_sink(tmp_path, tiny_repo, fake_model_server, "outputs-test")
    root = tmp_path / "outputs-test"
    assert (root / "outputs" / "response.txt").exists()
    assert (root / "result.json").exists()


@pytest.mark.integration
def test_result_dict_exposes_artifacts_dir(tmp_path, tiny_repo, fake_model_server):
    fake_model_server.set_responses([text_response(_approve_json())])
    result = _run_with_sink(tmp_path, tiny_repo, fake_model_server, "artifacts-dir-test")
    assert result["artifacts_dir"] == str(tmp_path / "artifacts-dir-test")


# ── Content tests ─────────────────────────────────────────────────────────────

@pytest.mark.integration
def test_meta_json_has_required_fields(tmp_path, tiny_repo, fake_model_server):
    fake_model_server.set_responses([text_response(_approve_json())])
    _run_with_sink(tmp_path, tiny_repo, fake_model_server, "meta-fields-test")
    meta = json.loads((tmp_path / "meta-fields-test" / "meta.json").read_text())
    for field in ("task_id", "role", "recipe", "started_at", "finished_at", "model", "result"):
        assert field in meta, f"meta.json missing field: {field}"
    assert meta["result"]["succeeded"] is True


@pytest.mark.integration
def test_meta_json_stores_params(tmp_path, tiny_repo, fake_model_server):
    """Params (including resolved workspace) are persisted in meta.json for replay."""
    fake_model_server.set_responses([text_response(_approve_json())])
    _run_with_sink(tmp_path, tiny_repo, fake_model_server, "params-test")
    meta = json.loads((tmp_path / "params-test" / "meta.json").read_text())
    assert "params" in meta
    assert "workspace" in meta["params"]


@pytest.mark.integration
def test_rendered_task_contains_workspace(tmp_path, tiny_repo, fake_model_server):
    """The reviewer recipe renders {{ workspace }} — artifact must reflect the actual path.

    {{ workspace }} appears in the recipe's `instructions:` block, which is
    rendered into `system.md`. The `prompt:` block (rendered to `task.md`) does
    not reference workspace, so we assert on system.md.
    """
    fake_model_server.set_responses([text_response(_approve_json())])
    _run_with_sink(tmp_path, tiny_repo, fake_model_server, "rendered-ws-test")
    system_md = (tmp_path / "rendered-ws-test" / "rendered" / "system.md").read_text()
    assert str(tiny_repo) in system_md


@pytest.mark.integration
def test_run_without_task_id_produces_no_artifacts(tmp_path, tiny_repo, fake_model_server):
    """run_role with no task_id returns artifacts_dir=None and writes no artifact dir."""
    from factory.scripts.run_role import run_role
    fake_model_server.set_responses([text_response(_approve_json())])
    task_path = Path(__file__).parent / "fixtures" / "tasks" / "review_simple.json"

    artifacts_out = tmp_path / "artifacts"
    artifacts_out.mkdir()

    result = run_role(
        str(task_path),
        workspace=str(tiny_repo),
        fake_model_url=fake_model_server.base_url,
        artifacts_base_dir=str(artifacts_out),
    )
    # No task_id → no sink → no directory under artifacts_out.
    assert result["artifacts_dir"] is None
    assert not any(artifacts_out.iterdir())
