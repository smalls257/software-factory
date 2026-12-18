"""Pure unit tests for ArtifactsSink — no PI subprocess, no fake model.

Covers:
- write_meta / write_rendered create files before the run starts.
- append_event writes incrementally to stream/pi_events.jsonl.
- finalize writes outputs/ and patches meta.json.
- Partial-write survival: meta.json and events are intact when finalize never runs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from factory.artifacts import ArtifactsSink


@pytest.fixture
def sink(tmp_path: Path) -> ArtifactsSink:
    return ArtifactsSink.for_task("task-unit-001", "reviewer", base_dir=str(tmp_path))


# ── Directory creation ────────────────────────────────────────────────────────

def test_for_task_creates_root_directory(tmp_path: Path) -> None:
    ArtifactsSink.for_task("abc-123", "reviewer", base_dir=str(tmp_path))
    assert (tmp_path / "abc-123").is_dir()


def test_for_task_is_idempotent(tmp_path: Path) -> None:
    # Called twice with the same task_id should not raise.
    ArtifactsSink.for_task("dup", "coder", base_dir=str(tmp_path))
    ArtifactsSink.for_task("dup", "coder", base_dir=str(tmp_path))
    assert (tmp_path / "dup").is_dir()


# ── write_meta ────────────────────────────────────────────────────────────────

def test_write_meta_creates_meta_json(sink: ArtifactsSink) -> None:
    sink.write_meta(recipe="reviewer.yaml", model_provider="compat_chat", model_id="gpt-4", base_url=None)
    meta = json.loads((sink.root / "meta.json").read_text())
    assert meta["task_id"] == "task-unit-001"
    assert meta["role"] == "reviewer"
    assert meta["recipe"] == "reviewer.yaml"
    assert meta["model"]["provider"] == "compat_chat"
    assert meta["model"]["id"] == "gpt-4"
    assert "started_at" in meta


def test_write_meta_stores_params(sink: ArtifactsSink) -> None:
    sink.write_meta(
        recipe="reviewer.yaml", model_provider=None, model_id=None, base_url=None,
        params={"workspace": "/tmp/repo", "branch": "main"},
    )
    meta = json.loads((sink.root / "meta.json").read_text())
    assert meta["params"]["workspace"] == "/tmp/repo"
    assert meta["params"]["branch"] == "main"


def test_write_meta_omits_params_key_when_none(sink: ArtifactsSink) -> None:
    sink.write_meta(recipe="reviewer.yaml", model_provider=None, model_id=None, base_url=None)
    meta = json.loads((sink.root / "meta.json").read_text())
    assert "params" not in meta


# ── write_rendered ────────────────────────────────────────────────────────────

def test_write_rendered_creates_system_and_task(sink: ArtifactsSink) -> None:
    sink.write_rendered("the system prompt", "the task prompt")
    rendered = sink.root / "rendered"
    assert (rendered / "system.md").read_text() == "the system prompt"
    assert (rendered / "task.md").read_text() == "the task prompt"


def test_write_rendered_writes_model_config(sink: ArtifactsSink) -> None:
    sink.write_rendered("s", "t", model_config={"provider": "custom", "base_url": "http://x/v1"})
    cfg = json.loads((sink.root / "rendered" / "model_config.json").read_text())
    assert cfg["provider"] == "custom"


def test_write_rendered_writes_mcp_servers(sink: ArtifactsSink) -> None:
    sink.write_rendered("s", "t", mcp_servers={"my-server": {"command": "npx"}})
    servers = json.loads((sink.root / "rendered" / "mcp_servers.json").read_text())
    assert "my-server" in servers


def test_write_rendered_omits_optional_files_when_none(sink: ArtifactsSink) -> None:
    sink.write_rendered("s", "t")
    rendered = sink.root / "rendered"
    assert not (rendered / "model_config.json").exists()
    assert not (rendered / "mcp_servers.json").exists()


# ── append_event ──────────────────────────────────────────────────────────────

def test_append_event_creates_jsonl(sink: ArtifactsSink) -> None:
    sink.append_event({"type": "message_update", "seq": 1})
    sink.append_event({"type": "turn_end", "seq": 2})
    lines = (sink.root / "stream" / "pi_events.jsonl").read_text().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["type"] == "message_update"
    assert json.loads(lines[1])["type"] == "turn_end"


def test_append_event_accumulates_across_calls(sink: ArtifactsSink) -> None:
    for i in range(5):
        sink.append_event({"type": "tick", "n": i})
    lines = (sink.root / "stream" / "pi_events.jsonl").read_text().splitlines()
    assert len(lines) == 5


# ── finalize ──────────────────────────────────────────────────────────────────

def test_finalize_writes_response_txt(sink: ArtifactsSink) -> None:
    sink.write_meta(recipe="reviewer.yaml", model_provider=None, model_id=None, base_url=None)
    sink.finalize(succeeded=True, status="completed", tokens=120, returncode=0, text="hello output")
    assert (sink.root / "outputs" / "response.txt").read_text() == "hello output"


def test_finalize_writes_result_json(sink: ArtifactsSink) -> None:
    sink.write_meta(recipe="reviewer.yaml", model_provider=None, model_id=None, base_url=None)
    sink.finalize(succeeded=True, status="completed", tokens=120, returncode=0, text="")
    result = json.loads((sink.root / "result.json").read_text())
    assert result["succeeded"] is True
    assert result["status"] == "completed"
    assert result["tokens"] == 120
    assert result["returncode"] == 0
    assert "finished_at" in result


def test_finalize_writes_structured_json(sink: ArtifactsSink) -> None:
    sink.write_meta(recipe="reviewer.yaml", model_provider=None, model_id=None, base_url=None)
    sink.finalize(
        succeeded=True, status="completed", tokens=50, returncode=0,
        text="", structured={"findings": []},
    )
    data = json.loads((sink.root / "outputs" / "structured.json").read_text())
    assert data["findings"] == []


def test_finalize_omits_structured_json_when_none(sink: ArtifactsSink) -> None:
    sink.write_meta(recipe="reviewer.yaml", model_provider=None, model_id=None, base_url=None)
    sink.finalize(succeeded=False, status="error", tokens=0, returncode=1, text="")
    assert not (sink.root / "outputs" / "structured.json").exists()


def test_finalize_patches_meta_json(sink: ArtifactsSink) -> None:
    sink.write_meta(recipe="reviewer.yaml", model_provider=None, model_id=None, base_url=None)
    sink.finalize(succeeded=True, status="completed", tokens=88, returncode=0, text="")
    meta = json.loads((sink.root / "meta.json").read_text())
    assert "finished_at" in meta
    assert meta["result"]["succeeded"] is True
    assert meta["result"]["tokens"] == 88


# ── Partial-write survival ────────────────────────────────────────────────────

def test_partial_write_meta_readable_without_finalize(sink: ArtifactsSink) -> None:
    """meta.json is valid JSON even when the run crashes before finalize."""
    sink.write_meta(recipe="reviewer.yaml", model_provider=None, model_id=None, base_url=None)
    # No finalize — simulate a crash.
    meta = json.loads((sink.root / "meta.json").read_text())
    assert meta["task_id"] == "task-unit-001"
    assert "finished_at" not in meta


def test_partial_write_events_readable_without_finalize(sink: ArtifactsSink) -> None:
    """pi_events.jsonl is valid even when finalize is never called."""
    sink.append_event({"type": "message_update", "delta": "partial"})
    events_file = sink.root / "stream" / "pi_events.jsonl"
    assert events_file.exists()
    assert json.loads(events_file.read_text().strip())["type"] == "message_update"


def test_both_pre_run_files_exist_after_crash(sink: ArtifactsSink) -> None:
    """meta.json and rendered/ are intact even if the subprocess never starts."""
    sink.write_meta(recipe="reviewer.yaml", model_provider=None, model_id=None, base_url=None)
    sink.write_rendered("sys prompt text", "task prompt text")
    # Simulate: crash before PI subprocess is launched.
    assert (sink.root / "meta.json").exists()
    assert (sink.root / "rendered" / "system.md").exists()
    assert (sink.root / "rendered" / "task.md").exists()
