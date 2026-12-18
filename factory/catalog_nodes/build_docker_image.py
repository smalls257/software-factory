"""Builds + pushes a Docker image. Writes artifact_ref=registry/image:tag into lifecycle_context."""

from __future__ import annotations

import asyncio
import logging
import subprocess

from factory.action_descriptor import describe_catalog_action
from factory.catalog_nodes._base import CatalogNode, CatalogNodeImpl, SecretReq
from factory.catalog_nodes._host_docker_gate import require_project_opt_in
from factory.catalog_nodes._github_client import RegistryCredential, fetch_registry_token
from factory.state import FactoryState

_log = logging.getLogger(__name__)
# Hosts where `docker login` is expected to be skipped — local insecure registry
# for dev/CI. Anything else without credentials triggers a warning so an
# operator misconfig doesn't push anonymously to a private registry silently.
_LOCAL_DEV_REGISTRY_HOSTS = frozenset({"localhost", "127.0.0.1", "registry"})


CATALOG_NODE = CatalogNode(
    name="build_docker_image",
    description=(
        "Builds a Docker image and pushes it to a registry, then records artifact_ref. "
        "Use when a deploy needs a pushed image to reference. "
        "Do not use to deploy or restart anything (the deploy actions do that)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "context_path": {"type": "string"},
            "registry": {"type": "string"},
            "image": {"type": "string"},
            "tag": {"type": "string"},
            "dockerfile": {"type": "string"},
        },
        "required": ["context_path", "registry", "image"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "artifact_ref": {"type": "string"},
        },
    },
    declared_writes=["artifact_ref"],
    timeout_seconds=900,
)

# REGISTRY_USER / REGISTRY_PASSWORD are env-scoped optional — local dev/test against
# an insecure registry needs no auth, and GHCR pushes mint a credential pair at
# runtime via the orchestrator. The node tolerates None for both.
REQUIRED_SECRETS: list[SecretReq] = [
    SecretReq("REGISTRY_USER", scope_kind="env",
              description="Registry user for `docker login`", required=False),
    SecretReq("REGISTRY_PASSWORD", scope_kind="env",
              description="Registry credential for `docker push`", required=False),
]

ACTION = describe_catalog_action(
    CATALOG_NODE, version=2, title="Build Docker image", tags=("deploy",), secrets=REQUIRED_SECRETS,
)

_REQUIRED_PARAMS = ("context_path", "registry", "image")


def _validate_params(params: dict) -> str | None:
    missing = [k for k in _REQUIRED_PARAMS if not params.get(k)]
    return f"missing required param(s): {', '.join(missing)}" if missing else None


def _artifact_ref(params: dict, ctx: dict) -> str:
    registry = params["registry"]
    image = params["image"]
    tag = params.get("tag") or f"sha-{ctx.get('commit_sha', 'unknown')}"
    return f"{registry}/{image}:{tag}"


async def _docker_login(registry: str, user: str, password: str) -> str | None:
    result = await asyncio.to_thread(
        subprocess.run,
        ["docker", "login", registry, "-u", user, "--password-stdin"],
        input=password,
        capture_output=True,
        text=True,
    )
    return result.stderr.strip() if result.returncode != 0 else None


async def _docker_build(dockerfile: str | None, artifact_ref: str, context_path: str) -> str | None:
    cmd = ["docker", "build", "-t", artifact_ref]
    if dockerfile:
        cmd += ["-f", dockerfile]
    cmd.append(context_path)
    result = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True)
    return result.stderr.strip() if result.returncode != 0 else None


async def _docker_push(artifact_ref: str) -> str | None:
    result = await asyncio.to_thread(
        subprocess.run, ["docker", "push", artifact_ref], capture_output=True, text=True
    )
    return result.stderr.strip() if result.returncode != 0 else None


def _is_local_dev_registry(registry: str) -> bool:
    host = registry.split("/", 1)[0].lower().split(":", 1)[0]
    return host in _LOCAL_DEV_REGISTRY_HOSTS


async def _registry_credential(
    registry: str, ctx: dict, secrets: dict
) -> RegistryCredential | None:
    """Mint a runtime token for ghcr.io targets, fall back to seeded credentials
    elsewhere, return None for explicitly local/insecure-dev registries. For any
    other registry without seeded credentials we warn — the push will still hit
    docker, which is the source of truth on whether anonymous push is accepted,
    but the warning prevents silent misconfig."""
    host = registry.split("/", 1)[0].lower()
    if host == "ghcr.io" or host.startswith("ghcr.io:"):
        return await fetch_registry_token(ctx=ctx)
    user = secrets.get("REGISTRY_USER")
    password = secrets.get("REGISTRY_PASSWORD")
    if user and password:
        return RegistryCredential(username=user, token=password)
    if not _is_local_dev_registry(registry):
        _log.warning(
            "no credentials for non-local registry %r — attempting anonymous push; "
            "set REGISTRY_USER/REGISTRY_PASSWORD if the registry requires auth",
            registry,
        )
    return None


async def _execute_docker_pipeline(
    params: dict, artifact_ref: str, credential: RegistryCredential | None,
) -> str | None:
    if credential is not None:
        if err := await _docker_login(params["registry"], credential.username, credential.token):
            return err
    if err := await _docker_build(params.get("dockerfile"), artifact_ref, params["context_path"]):
        return err
    return await _docker_push(artifact_ref)


class BuildDockerImage(CatalogNodeImpl):
    async def run(self, state: FactoryState) -> FactoryState:
        ctx = state.lifecycle_context or {}
        params = ctx.get("params") or {}

        if err := require_project_opt_in(state) or _validate_params(params):
            return self._fail(state, ctx, err)

        ref = _artifact_ref(params, ctx)
        secrets = ctx.get("secrets") or {}
        credential = await _registry_credential(params["registry"], ctx, secrets)

        if err := await _execute_docker_pipeline(params, ref, credential):
            return self._fail(state, ctx, err)

        ctx["artifact_ref"] = ref
        state.lifecycle_context = ctx
        return state

    @staticmethod
    def _fail(state: FactoryState, ctx: dict, msg: str) -> FactoryState:
        state.error = msg
        state.lifecycle_context = ctx
        return state


NODE_IMPL = BuildDockerImage()
