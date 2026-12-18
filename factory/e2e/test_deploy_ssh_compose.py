"""Compose contract test: real SSH deploy against linuxserver/openssh-server fixture."""

from __future__ import annotations

import asyncio
import json
import subprocess

import pytest

from factory.blueprints.catalog_node_runner import run_catalog_node


class _StaticSecrets:
    def __init__(self, pem: str) -> None:
        self._pem = pem

    async def resolve_plaintext(self, *, run_id: str, refs: list[str]) -> dict[str, str]:
        return {"SSH_DEPLOY_KEY": self._pem}

    async def resolve_plaintext_optional(
        self, *, run_id: str, refs: list[str]
    ) -> dict[str, str]:
        return {}


@pytest.mark.compose
def test_deploy_writes_compose_and_runs_up(compose_stack, tmp_path):
    key_path = tmp_path / "id_ed25519"
    subprocess.run(
        ["ssh-keygen", "-t", "ed25519", "-N", "", "-f", str(key_path)],
        check=True,
    )
    pub_key = (key_path.with_suffix(".pub")).read_text().strip()
    # Install the generated public key into the sshd container for the deploy user.
    # Use `docker compose exec` so the runtime resolves the container from the
    # compose project rather than relying on the inferred name `compose-sshd-1`,
    # which breaks when the project name or replica count changes.
    subprocess.run(
        [
            "docker", "compose", "-f", str(compose_stack.compose_file), "exec", "-T", "sshd",
            "sh", "-c",
            f"mkdir -p ~/.ssh && echo '{pub_key}' >> ~/.ssh/authorized_keys"
            f" && chmod 600 ~/.ssh/authorized_keys",
        ],
        check=True,
    )
    pem = key_path.read_text()

    final = asyncio.run(run_catalog_node(
        catalog_name="deploy_over_ssh",
        params={
            "host": compose_stack.ssh_host,
            "user": compose_stack.ssh_user,
            "compose_path": "/opt/app/docker-compose.yml",
            "port": compose_stack.ssh_port,
            "url": "https://deploy.example.test",
        },
        lifecycle_context_json=json.dumps({
            "artifact_ref": "registry.example.test/app:sha-abc123",
        }),
        run_id="r-deploy-ssh",
        secret_resolver=_StaticSecrets(pem),
    ))
    assert final.get("artifact_ref") == "registry.example.test/app:sha-abc123"
    assert final.get("previous_artifact_ref") == "registry.example.test/app:sha-abc123"
    assert final.get("deployed_url") == "https://deploy.example.test"
    assert "error" not in final
