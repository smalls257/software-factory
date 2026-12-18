"""role_runner reads and manages the output handoff through the sandbox port.

A remote workspace (a Codespace) has no host bind-mount, so a role's output file
exists only inside the sandbox. These tests fail if role_runner goes back to
touching host paths whenever a sandbox id is present.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from factory import role_runner, role_output_handoff, role_missing_output
from factory.schemas.coder_output import CoderOutput

SANDBOX = "cs-1"
OUT = Path("/workspace/repo/.pi-output/coder.json")
VALID = {"status": "done", "summary": "ok", "files_changed": ["a.py"]}


def _done(stdout="", rc=0, stderr=""):
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=stdout, stderr=stderr)


def test_output_path_is_the_sandbox_path_when_a_sandbox_exists():
    cfg = {"output_file": ".pi-output/coder.json"}
    assert role_runner._output_file_path(cfg, "/host/ws", SANDBOX) == OUT
    assert role_runner._output_file_path(cfg, "/host/ws") == Path("/host/ws/.pi-output/coder.json")
    assert role_runner._output_file_path({}, "/host/ws", SANDBOX) is None


def test_read_output_goes_through_read_sandbox_file(monkeypatch):
    seen = []
    monkeypatch.setattr(role_output_handoff, "read_sandbox_file",
                        lambda sid, path: seen.append((sid, path)) or json.dumps(VALID))

    parsed, category, error = role_runner._read_output(OUT, CoderOutput, [], None, "", SANDBOX)

    assert seen == [(SANDBOX, str(OUT))]
    assert parsed is not None and (category, error) == (None, "")


def test_missing_sandbox_file_names_the_directory_listing_from_inside_the_sandbox(monkeypatch):
    monkeypatch.setattr(role_output_handoff, "read_sandbox_file", lambda *a: None)
    listed = []
    monkeypatch.setattr(role_missing_output, "exec_in_sandbox",
                        lambda sid, cmd, **kw: listed.append(cmd) or _done(stdout="reviewer.json\n"))

    parsed, category, error = role_runner._read_output(OUT, CoderOutput, [], None, "", SANDBOX)

    assert parsed is None and category is not None
    assert "['reviewer.json']" in error
    assert listed == [["ls", "-1", str(OUT.parent)]]


def test_missing_sandbox_directory_is_reported_as_absent(monkeypatch):
    monkeypatch.setattr(role_output_handoff, "read_sandbox_file", lambda *a: None)
    monkeypatch.setattr(role_missing_output, "exec_in_sandbox", lambda *a, **k: _done(rc=2))

    _, _, error = role_runner._read_output(OUT, CoderOutput, [], None, "", SANDBOX)

    assert "directory does not exist" in error


def test_a_failed_sandbox_read_is_an_unreadable_file_not_a_missing_one(monkeypatch):
    def broken(*a):
        raise RuntimeError("connection lost")

    monkeypatch.setattr(role_output_handoff, "read_sandbox_file", broken)

    parsed, category, error = role_runner._read_output(OUT, CoderOutput, [], None, "", SANDBOX)

    assert parsed is None and category is None
    assert "could not read output file: connection lost" in error


def test_recovered_verdict_after_kill_reads_inside_the_sandbox(monkeypatch):
    monkeypatch.setattr(role_output_handoff, "read_sandbox_file", lambda *a: json.dumps(VALID))
    assert role_runner._recovered_verdict_after_kill(OUT, CoderOutput, SANDBOX) is not None


def test_prepare_and_cleanup_run_in_the_sandbox_not_on_the_host(monkeypatch, tmp_path):
    commands = []
    monkeypatch.setattr(role_output_handoff, "exec_in_sandbox",
                        lambda sid, cmd, **kw: commands.append(cmd) or _done())

    role_runner._prepare_output_dir(OUT, None, SANDBOX)
    role_runner._cleanup_output(OUT, SANDBOX)

    assert commands == [["mkdir", "-p", str(OUT.parent)], ["rm", "-f", str(OUT)]]
    assert not OUT.parent.exists()


def test_prepare_in_sandbox_fails_loud_when_mkdir_fails(monkeypatch):
    monkeypatch.setattr(role_output_handoff, "exec_in_sandbox", lambda *a, **k: _done(rc=1, stderr="denied"))
    try:
        role_runner._prepare_output_dir(OUT, None, SANDBOX)
    except RuntimeError as exc:
        assert "denied" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_host_paths_still_work_without_a_sandbox(tmp_path):
    out = tmp_path / ".pi-output" / "coder.json"
    role_runner._prepare_output_dir(out, None)
    out.write_text(json.dumps(VALID))

    parsed, _, _ = role_runner._read_output(out, CoderOutput, [])
    role_runner._cleanup_output(out)

    assert parsed is not None and not out.exists()
