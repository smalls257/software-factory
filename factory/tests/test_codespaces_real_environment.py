"""A Codespace's real home and SSH server are facts learned from it, not assumed from the default image.

Real runs on 2026-12-17 against a `typescript-node:22` devcontainer (user `node`) failed twice: the
CLI engine staged its submit server under the declared /home/codespace, and a devcontainer without
sshd burned six retries before its cause surfaced.
"""
from __future__ import annotations

import subprocess

import pytest

import factory.agent_workspace._codespaces_ready as ready
import factory.agent_workspace.codespaces as codespaces
from factory.engines.types import EngineToolchain

NO_SSHD_STDERR = (
    "error getting ssh server details: failed to start SSH server: "
    "error starting ssh server: Process exited with status 1\n"
)
PROVISIONING_STDERR = "error getting ssh server details: Codespace is not running (state: Starting)\n"


def _result(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["gh"], returncode=returncode, stdout=stdout, stderr=stderr)


class SshStub:
    """exec_in_sandbox answering from a script of results; counts the calls it served."""

    def __init__(self, *results: subprocess.CompletedProcess[str]) -> None:
        self._results = list(results)
        self.calls = 0

    def __call__(self, sandbox_id, cmd, cwd=None, timeout=None):
        self.calls += 1
        return self._results[min(self.calls, len(self._results)) - 1]


@pytest.fixture
def ssh(monkeypatch):
    monkeypatch.setattr(ready.time, "sleep", lambda _seconds: None)

    def install(*results):
        stub = SshStub(*results)
        monkeypatch.setattr(ready, "exec_in_sandbox", stub)
        return stub

    return install


def test_every_declared_path_moves_to_the_real_home(ssh):
    ssh(_result(stdout="/home/node\n"))
    resolved = codespaces.resolve_toolchains("cs", codespaces.engine_support(None, {}).value.toolchains)
    assert resolved["cli"].home == "/home/node"
    assert resolved["cli"].artifact_root == "/home/node/.factory-artifacts"
    assert resolved["cli"].version == "unprobed"


@pytest.mark.parametrize("stdout", ["", "node\n", "relative/home"])
def test_a_home_that_is_not_an_absolute_path_is_refused(ssh, stdout):
    ssh(_result(stdout=stdout))
    with pytest.raises(RuntimeError, match="could not resolve \\$HOME"):
        codespaces.resolve_toolchains("cs", {"cli": EngineToolchain("v", "/home/codespace", "/a")})


def test_a_failed_home_probe_is_refused_not_defaulted(ssh):
    ssh(_result(returncode=255, stderr="ssh: connect timed out"))
    with pytest.raises(RuntimeError, match="connect timed out"):
        codespaces.resolve_toolchains("cs", {"cli": EngineToolchain("v", "/home/codespace", "/a")})


def test_a_missing_ssh_server_fails_on_the_first_attempt_naming_the_fix(ssh):
    stub = ssh(_result(returncode=1, stderr=NO_SSHD_STDERR))
    with pytest.raises(RuntimeError, match="ghcr.io/devcontainers/features/sshd:1"):
        ready.await_ready("cs")
    assert stub.calls == 1


def test_a_codespace_still_provisioning_keeps_being_retried(ssh):
    stub = ssh(_result(returncode=1, stderr=PROVISIONING_STDERR), _result(returncode=1, stderr=PROVISIONING_STDERR), _result())
    ready.await_ready("cs")
    assert stub.calls == 3


def test_exhausted_retries_report_the_last_stderr(ssh):
    ssh(_result(returncode=1, stderr=PROVISIONING_STDERR))
    with pytest.raises(RuntimeError, match="Codespace is not running"):
        ready.await_ready("cs")


def test_setup_records_the_resolved_home_for_the_run(ssh):
    import asyncio

    from factory import pipeline_setup
    from factory.state import FactoryState

    ssh(_result(stdout="/home/node"))
    declared = codespaces.engine_support(None, {}).value.toolchains
    state = FactoryState(task="t", repo="o/r", workspace="/workspace/repo", branch="b", engine_toolchains=dict(declared))
    resolved = asyncio.run(pipeline_setup._with_resolved_toolchains(state, "cs", "codespaces"))
    assert resolved.engine_toolchains["cli"].artifact_root == "/home/node/.factory-artifacts"


def test_a_backend_with_exact_declarations_is_left_alone():
    from factory.agent_workspace import resolve_toolchains

    declared = {"cli": EngineToolchain("host", "/h", "/h/a")}
    assert resolve_toolchains(None, declared, mode="local") == declared
