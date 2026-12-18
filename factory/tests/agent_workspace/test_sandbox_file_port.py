"""The three port functions that replaced host assumptions in pi.py and role_runner.py.

`write_sandbox_file` replaces a hardcoded container-CLI write, `read_sandbox_file`
replaces a host bind-mount read, and `open_interactive_process` / `interactive_argv`
replace a hardcoded container exec. The docker and local backends are asserted
here; the codespaces backend has its own file.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from factory.agent_workspace import _sandbox_files, dispatcher, docker, local


def _done(stdout="", stderr="", rc=0):
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=stdout, stderr=stderr)


# ── docker ───────────────────────────────────────────────────────────────────

def test_docker_interactive_argv_keeps_stdin_open_and_forwards_env():
    argv = docker.interactive_argv("c1", ["pi", "--mode", "rpc"], {"PI_MODEL": "m"}, "/workspace/repo")
    assert argv == ["docker", "exec", "-w", "/workspace/repo", "-i", "-e", "PI_MODEL=m",
                    "c1", "pi", "--mode", "rpc"]


def test_docker_rewrites_host_loopback_in_forwarded_env():
    argv = docker.interactive_argv("c1", ["pi"], {"OPENAI_BASE_URL": "http://localhost:8080/v1"})
    assert "OPENAI_BASE_URL=http://host.docker.internal:8080/v1" in argv


def test_docker_host_url_rewrites_both_loopback_spellings():
    assert docker.host_url_for_sandbox("http://127.0.0.1:1/x") == "http://host.docker.internal:1/x"
    assert docker.host_url_for_sandbox("http://localhost:1/x") == "http://host.docker.internal:1/x"


def test_docker_open_interactive_process_pipes_stdio(monkeypatch):
    captured = {}
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kw: captured.update(argv=argv, **kw) or "p")

    assert docker.open_interactive_process("c1", ["pi"], {}) == "p"
    assert captured["argv"][:2] == ["docker", "exec"]
    assert captured["stdin"] == captured["stdout"] == captured["stderr"] == subprocess.PIPE


def test_docker_write_streams_content_into_the_container(monkeypatch):
    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: seen.update(argv=argv, **kw) or _done())

    docker.write_sandbox_file("c1", "/sbx/home/.pi/agent/models.json", "{}")

    assert seen["argv"][:5] == ["docker", "exec", "-i", "c1", "bash"]
    assert "mkdir -p /sbx/home/.pi/agent" in seen["argv"][-1]
    assert seen["input"] == "{}"


def test_docker_write_failure_raises(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _done(rc=1, stderr="read-only fs"))
    with pytest.raises(RuntimeError, match="read-only fs"):
        docker.write_sandbox_file("c1", "/x/y", "c")


@pytest.mark.parametrize("result,expected", [
    (_done(stdout="body"), "body"),
    (_done(stdout=""), ""),
    (_done(rc=_sandbox_files.MISSING_FILE_EXIT_CODE), None),
])
def test_docker_read_distinguishes_absent_from_empty(monkeypatch, result, expected):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: result)
    assert docker.read_sandbox_file("c1", "/p") == expected


def test_docker_read_failure_raises(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _done(rc=1, stderr="no such container"))
    with pytest.raises(RuntimeError, match="no such container"):
        docker.read_sandbox_file("c1", "/p")


# ── local ────────────────────────────────────────────────────────────────────

def test_local_write_then_read_round_trips_and_creates_parents(tmp_path):
    path = str(tmp_path / "a" / "b" / "out.json")
    local.write_sandbox_file(None, path, '{"x": 1}')
    assert local.read_sandbox_file(None, path) == '{"x": 1}'


def test_local_read_of_absent_file_is_none(tmp_path):
    assert local.read_sandbox_file(None, str(tmp_path / "missing")) is None


def test_local_host_url_is_unchanged():
    assert local.host_url_for_sandbox("http://localhost:8080/v1") == "http://localhost:8080/v1"


class _NoWrap:
    def wrap_command(self, cmd):
        return list(cmd)


def test_local_interactive_argv_applies_the_isolation_strategy():
    class Wrap:
        def wrap_command(self, cmd):
            return ["sudo", "-u", "agent", *cmd]

    assert local.interactive_argv(None, ["pi"], {}, "/w", Wrap()) == ["sudo", "-u", "agent", "pi"]


def test_local_open_interactive_process_really_pipes_stdio(tmp_path):
    proc = local.open_interactive_process(
        None, [sys.executable, "-c", "import sys; print(sys.stdin.readline().upper(), end='')"],
        {}, str(tmp_path), _NoWrap(),
    )
    out, _ = proc.communicate(b"ping\n", timeout=20)
    assert out == b"PING\n"


# ── dispatcher parity ────────────────────────────────────────────────────────

PORT = [
    "create_sandbox", "destroy_sandbox", "exec_in_sandbox", "open_interactive_process",
    "interactive_argv", "write_sandbox_file", "read_sandbox_file", "sweep_orphaned_sandboxes",
    "host_url_for_sandbox",
]


@pytest.mark.parametrize("backend_name", ["local", "docker", "codespaces"])
def test_every_backend_implements_the_whole_port(backend_name):
    import importlib
    backend = importlib.import_module(f"factory.agent_workspace.{backend_name}")
    missing = [fn for fn in PORT if not callable(getattr(backend, fn, None))]
    assert not missing, f"{backend_name} lacks {missing}"


def test_dispatcher_exposes_the_whole_port():
    assert [fn for fn in PORT if not callable(getattr(dispatcher, fn, None))] == []


def test_dispatcher_routes_file_io_to_the_active_backend(monkeypatch):
    monkeypatch.setenv("FACTORY_SANDBOX_MODE", "docker")
    calls = []
    monkeypatch.setattr(docker, "write_sandbox_file", lambda *a: calls.append(("w", a)))
    monkeypatch.setattr(docker, "read_sandbox_file", lambda *a: calls.append(("r", a)) or "text")

    dispatcher.write_sandbox_file("c1", "/p", "c")

    assert dispatcher.read_sandbox_file("c1", "/p") == "text"
    assert calls == [("w", ("c1", "/p", "c")), ("r", ("c1", "/p"))]
