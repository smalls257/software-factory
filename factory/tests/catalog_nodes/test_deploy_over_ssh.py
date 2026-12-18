"""Unit tests for deploy_over_ssh catalog node."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

from factory.catalog_nodes.deploy_over_ssh import (
    CATALOG_NODE, NODE_IMPL, REQUIRED_SECRETS,
)
from factory.state import FactoryState

# A syntactically-valid PEM block — key parsing is mocked so the bytes never
# reach paramiko, but the value must be non-empty for the validation branch.
_TEST_PEM = "-----BEGIN OPENSSH PRIVATE KEY-----\nfake\n-----END OPENSSH PRIVATE KEY-----"

_BASE_PARAMS = {
    "host": "deploy.example.test",
    "user": "factory",
    "compose_path": "/opt/app/docker-compose.yml",
    "url": "https://h.test",
}


def _state(params: dict | None = None, secrets: dict | None = None) -> FactoryState:
    s = FactoryState(task="deploy", repo="o/r")
    ctx: dict = {"params": params if params is not None else _BASE_PARAMS}
    if secrets is not None:
        ctx["secrets"] = secrets
    else:
        ctx["secrets"] = {"SSH_DEPLOY_KEY": _TEST_PEM}
    ctx["artifact_ref"] = "registry.example.test/app:sha-abc123"
    s.lifecycle_context = ctx
    return s


def test_descriptor_declares_writes():
    assert "artifact_ref" in CATALOG_NODE.declared_writes
    assert "previous_artifact_ref" in CATALOG_NODE.declared_writes
    assert CATALOG_NODE.timeout_seconds == 600


def test_requires_ssh_deploy_key_secret():
    names = [r.name for r in REQUIRED_SECRETS]
    assert "SSH_DEPLOY_KEY" in names


def test_missing_ssh_key_fails_before_connecting():
    out = asyncio.run(NODE_IMPL.run(_state(secrets={})))
    assert out.error is not None
    assert "SSH_DEPLOY_KEY" in out.error


def test_happy_path_sets_artifact_and_previous_refs():
    mock_stdout = MagicMock()
    mock_stdout.read.return_value = b""
    mock_stdout.channel.recv_exit_status.return_value = 0

    mock_stderr = MagicMock()
    mock_stderr.read.return_value = b""

    mock_stdin = MagicMock()

    mock_client = MagicMock()
    mock_client.exec_command.return_value = (mock_stdin, mock_stdout, mock_stderr)

    with (
        patch("factory.catalog_nodes.deploy_over_ssh.paramiko.Ed25519Key.from_private_key", return_value=MagicMock()),
        patch("factory.catalog_nodes.deploy_over_ssh.paramiko.SSHClient", return_value=mock_client),
    ):
        out = asyncio.run(NODE_IMPL.run(_state()))

    assert out.error is None
    ctx = out.lifecycle_context or {}
    assert ctx.get("artifact_ref") == "registry.example.test/app:sha-abc123"
    # previous_artifact_ref records the artifact we just deployed so the paired
    # rollback_over_ssh node (Task 12) can reference it.
    assert ctx.get("previous_artifact_ref") == "registry.example.test/app:sha-abc123"
    assert ctx.get("deployed_url") == "https://h.test"


def test_ssh_exec_failure_sets_state_error():
    mock_stdout = MagicMock()
    mock_stdout.read.return_value = b""
    mock_stdout.channel.recv_exit_status.return_value = 1

    mock_stderr = MagicMock()
    mock_stderr.read.return_value = b"docker: command not found"

    mock_stdin = MagicMock()

    mock_client = MagicMock()
    mock_client.exec_command.return_value = (mock_stdin, mock_stdout, mock_stderr)

    with (
        patch("factory.catalog_nodes.deploy_over_ssh.paramiko.Ed25519Key.from_private_key", return_value=MagicMock()),
        patch("factory.catalog_nodes.deploy_over_ssh.paramiko.SSHClient", return_value=mock_client),
    ):
        out = asyncio.run(NODE_IMPL.run(_state()))

    assert out.error is not None
    assert "docker: command not found" in out.error


def test_pre_action_validation_failure_preserves_artifact_ref():
    # Regression for I4: missing-param failure must not strip the upstream
    # artifact_ref from ctx. Downstream rollback needs to see whether a build
    # actually happened.
    state = _state(params={"host": "h.test", "user": "u"})  # missing compose_path
    out = asyncio.run(NODE_IMPL.run(state))
    assert out.error is not None
    assert "compose_path" in out.error
    assert (out.lifecycle_context or {}).get("artifact_ref") == "registry.example.test/app:sha-abc123"


def test_missing_secret_failure_preserves_artifact_ref():
    # Anchor: missing-secret path also preserves artifact_ref so downstream
    # rollback always knows whether a build occurred, regardless of failure site.
    out = asyncio.run(NODE_IMPL.run(_state(secrets={})))
    assert out.error is not None
    assert (out.lifecycle_context or {}).get("artifact_ref") == "registry.example.test/app:sha-abc123"


def test_compose_command_quotes_compose_path():
    # Regression for I5: a path with shell metacharacters must not break the
    # mkdir/cat/compose chain. shlex.quote wraps the path in single quotes.
    from factory.catalog_nodes.deploy_over_ssh import DeployOverSsh
    cmd = DeployOverSsh._compose_command("/opt/app dir/compose.yml", "services: {}")
    assert "'/opt/app dir/compose.yml'" in cmd
    assert "/opt/app dir/compose.yml &&" not in cmd  # raw form must not appear
