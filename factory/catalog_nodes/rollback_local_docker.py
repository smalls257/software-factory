"""Local-host docker compose rollback — re-runs compose with previous_artifact_ref."""

from __future__ import annotations

import asyncio
import os
import subprocess

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._host_docker_gate import (
    HARDENED_DEFAULT_TEMPLATE, render_compose, require_project_opt_in,
)
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.state import FactoryState


CATALOG_NODE = CatalogNode(
    name="rollback_local_docker",
    description=(
        "Re-runs `docker compose up -d` on this machine with the previous artifact ref. "
        "Use when a deploy_to_local_docker went wrong and the old version must come back. "
        "Do not use for a remote host (rollback_over_ssh) or a first deploy."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "compose_path": {"type": "string"},
            "compose_template": {"type": "string"},
        },
        "required": ["compose_path"],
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

REQUIRED_SECRETS: list[SecretReq] = []

ACTION = describe_catalog_action(
    CATALOG_NODE, version=1, title="Roll back local Docker", tags=('deploy',),
    secrets=REQUIRED_SECRETS,
)

_DEFAULT_TEMPLATE = HARDENED_DEFAULT_TEMPLATE


class RollbackLocalDocker(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        params = ctx.get("params") or {}

        if err := require_project_opt_in(state) or self._validate(ctx, params):
            return self._fail(state, ctx, err)

        return await self._rollback(state, ctx, params)

    @staticmethod
    def _validate(ctx: dict, params: dict) -> str | None:
        if not ctx.get("previous_artifact_ref"):
            return "missing required context key: previous_artifact_ref"
        if not params.get("compose_path"):
            return "missing required param: compose_path"
        return None

    async def _rollback(self, state: FactoryState, ctx: dict, params: dict) -> FactoryState:
        prev = ctx["previous_artifact_ref"]
        compose_path = params["compose_path"]
        compose_yaml, problem = render_compose(params.get("compose_template") or _DEFAULT_TEMPLATE, prev)
        if problem:
            return self._fail(state, ctx, problem)

        if err := await asyncio.to_thread(self._write_compose, compose_path, compose_yaml):
            return self._fail(state, ctx, err)

        if err := await asyncio.to_thread(self._run_compose_up, compose_path):
            return self._fail(state, ctx, err)

        # Overwrite artifact_ref with the prior image so downstream nodes observe
        # the restored state. previous_artifact_ref is left untouched — it still
        # points to the image that failed, which operators need for diagnostics.
        ctx["artifact_ref"] = prev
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
    def _run_compose_up(compose_path: str) -> str | None:
        result = subprocess.run(
            ["docker", "compose", "-f", compose_path, "up", "-d"],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            return result.stderr.strip() or f"docker compose exited with code {result.returncode}"
        return None

    @staticmethod
    def _fail(state: FactoryState, ctx: dict, msg: str) -> FactoryState:
        # On rollback failure, do NOT overwrite artifact_ref — the failed deploy node
        # already left it in whatever state it was in; erasing it would hide from
        # downstream whether a partial deploy occurred.
        state.error = msg
        state.lifecycle_context = ctx
        return state


NODE_IMPL = RollbackLocalDocker()
