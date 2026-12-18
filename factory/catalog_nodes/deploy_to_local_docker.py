"""Local-host docker compose deploy — writes compose YAML and runs `docker compose up -d`."""

from __future__ import annotations

import asyncio
import os
import subprocess

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.catalog_nodes._host_docker_gate import HARDENED_DEFAULT_TEMPLATE, render_compose, require_project_opt_in
from factory.state import FactoryState


CATALOG_NODE = CatalogNode(
    name="deploy_to_local_docker",
    description=(
        "Writes a docker-compose.yml on this machine and runs `docker compose up -d` against its Docker. "
        "Use when the deploy target is the local Docker daemon. "
        "Do not use for a remote host (deploy_over_ssh) or to undo a deploy."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "compose_path": {"type": "string"},
            "compose_template": {"type": "string"},
            "url": {"type": "string"},
        },
        "required": ["compose_path"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "artifact_ref": {"type": "string"},
            "previous_artifact_ref": {"type": "string"},
            "deployed_url": {"type": "string"},
        },
    },
    declared_writes=["artifact_ref", "previous_artifact_ref", "deployed_url"],
    timeout_seconds=600,
)

REQUIRED_SECRETS: list[SecretReq] = []

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Deploy to local Docker", tags=('deploy',),
    secrets=REQUIRED_SECRETS,
)

_DEFAULT_TEMPLATE = HARDENED_DEFAULT_TEMPLATE


class DeployToLocalDocker(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        params = ctx.get("params") or {}

        if err := require_project_opt_in(state) or self._validate(ctx, params):
            return self._fail(state, ctx, err)

        return await self._deploy(state, ctx, params)

    @staticmethod
    def _validate(ctx: dict, params: dict) -> str | None:
        if not ctx.get("artifact_ref"):
            return "missing required context key: artifact_ref"
        if not params.get("compose_path"):
            return "missing required param: compose_path"
        return None

    async def _deploy(self, state: FactoryState, ctx: dict, params: dict) -> FactoryState:
        artifact_ref = ctx["artifact_ref"]
        compose_path = params["compose_path"]
        compose_yaml, problem = render_compose(params.get("compose_template") or _DEFAULT_TEMPLATE, artifact_ref)
        if problem:
            return self._fail(state, ctx, problem)

        if err := await asyncio.to_thread(self._write_compose, compose_path, compose_yaml):
            return self._fail(state, ctx, err)

        if err := await asyncio.to_thread(self._run_compose_up, compose_path):
            return self._fail(state, ctx, err)

        self._record_success(ctx, artifact_ref, params)
        state.lifecycle_context = ctx
        return state

    @staticmethod
    def _write_compose(compose_path: str, compose_yaml: str) -> str | None:
        try:
            # dirname returns empty string for files with no directory component; default to "."
            os.makedirs(os.path.dirname(compose_path) or ".", exist_ok=True)
            with open(compose_path, "w") as f:
                f.write(compose_yaml)
        except OSError as exc:
            return f"compose write failed: {exc}"
        return None

    @staticmethod
    def _compose_command(compose_path: str) -> list[str]:
        # list[str] argv — no shell parsing, no quoting concerns (CATALOG-NODE-R010).
        return ["docker", "compose", "-f", compose_path, "up", "-d"]

    @staticmethod
    def _run_compose_up(compose_path: str) -> str | None:
        result = subprocess.run(
            DeployToLocalDocker._compose_command(compose_path),
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            return result.stderr.strip() or f"docker compose exited with code {result.returncode}"
        return None

    @staticmethod
    def _record_success(ctx: dict, artifact_ref: str, params: dict) -> None:
        # deploy_to_local_docker deploys the same artifact_ref it received; we record
        # previous_artifact_ref explicitly so rollback_over_ssh has a rollback target
        # when the next deploy rotates artifact_ref forward.
        ctx["previous_artifact_ref"] = artifact_ref
        ctx["artifact_ref"] = artifact_ref
        if url := params.get("url"):
            ctx["deployed_url"] = url

    @staticmethod
    def _fail(state: FactoryState, ctx: dict, msg: str) -> FactoryState:
        # Preserve ctx as-is: pre-action failures have no partial state to scrub;
        # mid-deploy failures preserve evidence the operator needs to decide next steps.
        state.error = msg
        state.lifecycle_context = ctx
        return state


NODE_IMPL = DeployToLocalDocker()
