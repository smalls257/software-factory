"""SSH-based docker compose rollback — re-runs compose with previous_artifact_ref."""

from __future__ import annotations

import io
import shlex
import textwrap

import paramiko

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.state import FactoryState


CATALOG_NODE = CatalogNode(
    name="rollback_over_ssh",
    description=(
        "Connects to a host over SSH and re-runs `docker compose up -d` with the previous artifact ref. "
        "Use when a deploy_over_ssh went wrong and the old version must come back. "
        "Do not use for a local Docker rollback (rollback_local_docker) or a first deploy."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "host": {"type": "string"},
            "user": {"type": "string"},
            "compose_path": {"type": "string"},
            "port": {"type": "integer", "default": 22},
            "compose_template": {"type": "string"},
        },
        "required": ["host", "user", "compose_path"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "artifact_ref": {"type": "string"},
        },
    },
    declared_writes=["artifact_ref"],
    timeout_seconds=600,
)

REQUIRED_SECRETS: list[SecretReq] = [
    SecretReq(
        "SSH_DEPLOY_KEY",
        scope_kind="env",
        description="OpenSSH ed25519 private key for the deploy user",
    )
]

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Roll back over SSH", tags=('deploy',),
    secrets=REQUIRED_SECRETS,
)

_DEFAULT_TEMPLATE = textwrap.dedent("""\
    services:
      app:
        image: {artifact_ref}
        restart: unless-stopped
""")


class RollbackOverSsh(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        params = ctx.get("params") or {}
        secrets = ctx.get("secrets") or {}

        if err := self._validate(ctx, params, secrets):
            return self._fail(state, ctx, err)

        key, err = self._load_key(secrets["SSH_DEPLOY_KEY"])
        if err:
            return self._fail(state, ctx, err)

        return self._rollback(state, ctx, params, key)

    def _rollback(
        self,
        state: FactoryState,
        ctx: dict,
        params: dict,
        key: paramiko.PKey,
    ) -> FactoryState:
        prev = ctx["previous_artifact_ref"]
        template = params.get("compose_template") or _DEFAULT_TEMPLATE
        compose_yaml = self._render_compose(template, prev)
        cmd = self._compose_command(params["compose_path"], compose_yaml)

        if err := self._execute_remote(params, key, cmd):
            return self._fail(state, ctx, err)

        return self._record_success(state, ctx, prev)

    @staticmethod
    def _validate(ctx: dict, params: dict, secrets: dict) -> str | None:
        if not secrets.get("SSH_DEPLOY_KEY"):
            return "missing required secret: SSH_DEPLOY_KEY"
        if not ctx.get("previous_artifact_ref"):
            return "missing required context key: previous_artifact_ref"
        for key in ("host", "user", "compose_path"):
            if not params.get(key):
                return f"missing required param: {key}"
        return None

    @staticmethod
    def _load_key(pem: str) -> tuple[paramiko.PKey | None, str | None]:
        try:
            return paramiko.Ed25519Key.from_private_key(io.StringIO(pem)), None
        # paramiko raises a wide tree on key parse failure; surface as state.error.
        except Exception as exc:
            return None, f"SSH key parse failed: {type(exc).__name__}: {exc}"

    @staticmethod
    def _render_compose(template: str, artifact_ref: str) -> str:
        return template.format(artifact_ref=artifact_ref)

    @staticmethod
    def _compose_command(compose_path: str, compose_yaml: str) -> str:
        # compose_path arrives from operator-supplied params; shell-quote at use
        # to neutralise spaces and metacharacters. Template body is author-trusted
        # and intentionally not escaped (heredoc with literal EOF), so a template
        # containing the literal `EOF` line will still break — accept that limit
        # for Plan 3a.
        safe = shlex.quote(compose_path)
        return (
            f"mkdir -p $(dirname {safe}) && "
            f"cat > {safe} << 'EOF'\n{compose_yaml}\nEOF\n"
            f"docker compose -f {safe} pull && "
            f"docker compose -f {safe} up -d"
        )

    @staticmethod
    def _read_failure(stdout: str, rc: int, stderr: str) -> str | None:
        """Return a formatted error message when the remote command exits non-zero, else None."""
        if rc != 0:
            return stderr.strip() or f"remote exited with code {rc}"
        return None

    @staticmethod
    def _connect(params: dict, key: paramiko.PKey) -> paramiko.SSHClient:
        client = paramiko.SSHClient()
        # Host-key TOFU is acceptable for first-iteration deploy targets; harden later.
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            hostname=params["host"],
            port=int(params.get("port", 22)),
            username=params["user"],
            pkey=key,
            allow_agent=False,
            look_for_keys=False,
        )
        return client

    @staticmethod
    def _execute_remote(params: dict, key: paramiko.PKey, cmd: str) -> str | None:
        client = None
        try:
            client = RollbackOverSsh._connect(params, key)
            _, stdout, stderr = client.exec_command(cmd)
            rc = stdout.channel.recv_exit_status()
            return RollbackOverSsh._read_failure(
                stdout.read().decode(), rc, stderr.read().decode()
            )
        # paramiko and socket raise a wide tree; node contract: never raise.
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        finally:
            if client:
                client.close()

    @staticmethod
    def _record_success(state: FactoryState, ctx: dict, prev: str) -> FactoryState:
        # Rollback overwrites artifact_ref with the prior image so downstream nodes
        # observe the restored state; previous_artifact_ref is intentionally left
        # untouched — it still points to the image that failed, which operators may
        # need for diagnostics.
        ctx["artifact_ref"] = prev
        state.lifecycle_context = ctx
        return state

    @staticmethod
    def _fail(state: FactoryState, ctx: dict, msg: str) -> FactoryState:
        # On rollback failure we do NOT clear artifact_ref — the failed deploy node
        # already left it in whatever state it was in; erasing it here would hide
        # from downstream whether a partial deploy occurred.
        state.error = msg
        state.lifecycle_context = ctx
        return state


NODE_IMPL = RollbackOverSsh()
