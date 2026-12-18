"""Unit tests for rollback_over_ssh catalog node."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from factory.catalog_nodes.rollback_over_ssh import (
    CATALOG_NODE, NODE_IMPL, REQUIRED_SECRETS,
)
from factory.state import FactoryState


_TEST_PEM = """\
-----BEGIN OPENSSH PRIVATE KEY-----
xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
-----END OPENSSH PRIVATE KEY-----
"""


def _state(prev_artifact: str | None) -> FactoryState:
    s = FactoryState(task="rollback", repo="o/r")
    s.lifecycle_context = {
        "params": {"host": "h.test", "user": "factory",
                   "compose_path": "/srv/app/compose.yml"},
        "secrets": {"SSH_DEPLOY_KEY": _TEST_PEM},
        "previous_artifact_ref": prev_artifact,
        "artifact_ref": "registry:5000/app:sha-bad",
    }
    return s


def test_descriptor_declares_artifact_ref_writeback():
    assert "artifact_ref" in CATALOG_NODE.declared_writes
    names = {s.name for s in REQUIRED_SECRETS}
    assert "SSH_DEPLOY_KEY" in names


def test_no_previous_artifact_fails_with_clear_error():
    out = asyncio.run(NODE_IMPL.run(_state(prev_artifact=None)))
    assert "previous_artifact_ref" in (out.error or "")


def test_happy_path_re_invokes_compose_with_previous_ref():
    fake = MagicMock()
    fake_stdout = MagicMock()
    fake_stdout.channel.recv_exit_status.return_value = 0
    fake_stdout.read.return_value = b""
    fake_stderr = MagicMock()
    fake_stderr.read.return_value = b""
    fake.exec_command.return_value = (MagicMock(), fake_stdout, fake_stderr)
    with patch("factory.catalog_nodes.rollback_over_ssh.paramiko.SSHClient",
               return_value=fake), \
         patch("factory.catalog_nodes.rollback_over_ssh.paramiko.Ed25519Key.from_private_key",
               return_value=MagicMock()):
        out = asyncio.run(NODE_IMPL.run(_state(prev_artifact="registry:5000/app:sha-good")))

    assert out.error is None
    assert out.lifecycle_context["artifact_ref"] == "registry:5000/app:sha-good"
    cmd = fake.exec_command.call_args[0][0]
    assert "registry:5000/app:sha-good" in cmd


def test_compose_command_quotes_compose_path():
    # Regression for I5: a path with shell metacharacters must not break the
    # mkdir/cat/compose chain. shlex.quote wraps the path in single quotes.
    from factory.catalog_nodes.rollback_over_ssh import RollbackOverSsh
    cmd = RollbackOverSsh._compose_command("/opt/app dir/compose.yml", "services: {}")
    assert "'/opt/app dir/compose.yml'" in cmd
    assert "/opt/app dir/compose.yml &&" not in cmd  # raw form must not appear
