"""Git-backed & external plugin synchronization (Buffer/Sensor)."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .core.loop_payload import normalize_loop_payload
from .git_sync_parsers import ParsedArtifacts, parse_repository
from .git_sync_reconcile import SyncReport, deactivate_removed, sync_mcp_servers
from .models.artifact_models import ArtifactSource, Plugin, SyncOutcome

_ASKPASS_SCRIPT = '#!/bin/sh\ncase "$1" in\n  Username*|username*) printf \'%s\\n\' \'x-access-token\' ;;\n  *) printf \'%s\\n\' "$FACTORY_GIT_TOKEN" ;;\nesac\n'


GIT_TIMEOUT_SECONDS = 60.0


class GitSyncError(Exception):
    """Raised when syncing an artifact source fails."""
    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def _cache_dir() -> Path:
    return Path(os.environ.get("FACTORY_REGISTRY_CACHE_DIR", "/tmp/factory-registry"))


REGISTRY_TOKEN_ENV = "REGISTRY_GITHUB_TOKEN"
_GITHUB_HOST = "github.com"


async def _resolve_token(source: ArtifactSource) -> str | None:
    """The control plane's own read-only registry token, for github.com sources only.

    Violation prevented: Silent Fallback. A token minted by the orchestrator, or read from a
    caller-named env var, used to be sent to whatever host the source named; a missing token
    quietly became "try the ambient GITHUB_TOKEN". Now the mode is a closed set, the host is
    checked before the token is read, and a missing token is a 422 naming the variable.
    """
    if source.auth_mode == "none":
        return None
    _require_github_host(source.repo_url)
    if token := os.environ.get(REGISTRY_TOKEN_ENV, "").strip():
        return token
    raise GitSyncError(f"{REGISTRY_TOKEN_ENV} env var is not set; auth_mode='github_read' needs it", status_code=422)


def _require_github_host(repo_url: str) -> None:
    parts = urlsplit(repo_url)
    if parts.scheme == "https" and parts.hostname == _GITHUB_HOST:
        return
    raise GitSyncError(f"auth_mode='github_read' sends a token, so the repo must be an https://{_GITHUB_HOST}/ URL", status_code=422)


@contextlib.contextmanager
def _git_auth_env(token: str | None):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if not token:
        yield env
        return
    with tempfile.NamedTemporaryFile("w", prefix="git-askpass-", suffix=".sh", delete=False) as fp:
        fp.write(_ASKPASS_SCRIPT)
        askpass_path = fp.name
    os.chmod(askpass_path, 0o700)
    env["GIT_ASKPASS"] = askpass_path
    env["FACTORY_GIT_TOKEN"] = token
    try:
        yield env
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(askpass_path)


async def _run_git(args: list[str], *, env: dict[str, str], cwd: Path | None = None) -> str:
    proc = await asyncio.create_subprocess_exec("git", *args, cwd=str(cwd) if cwd else None, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=GIT_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as exc:
        # A git left running would keep writing to the cached checkout the next sync reuses.
        proc.kill()
        await proc.communicate()
        raise GitSyncError(f"git {' '.join(args[:2])} timed out after {GIT_TIMEOUT_SECONDS:.0f}s", status_code=504) from exc
    if proc.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip() or stdout.decode("utf-8", errors="replace").strip()
        raise GitSyncError(f"git {' '.join(args[:2])} failed: {detail}")
    return stdout.decode("utf-8", errors="replace")


async def _sync_git_workdir(source: ArtifactSource, token: str | None) -> tuple[Path, str]:
    root = _cache_dir().resolve()
    repo_dir = (root / source.name).resolve()
    if root not in repo_dir.parents:
        raise GitSyncError(f"Invalid source name for cache path: {source.name!r}", status_code=422)
    with _git_auth_env(token) as env:
        if (repo_dir / ".git").is_dir():
            await _run_git(["remote", "set-url", "origin", source.repo_url], cwd=repo_dir, env=env)
            await _run_git(["fetch", "--depth", "1", "origin", source.branch], cwd=repo_dir, env=env)
            await _run_git(["checkout", "-B", source.branch, "FETCH_HEAD"], cwd=repo_dir, env=env)
        else:
            if repo_dir.exists():
                shutil.rmtree(repo_dir)
            repo_dir.parent.mkdir(parents=True, exist_ok=True)
            await _run_git(["clone", "--depth", "1", "--branch", source.branch, source.repo_url, str(repo_dir)], env=env)
        commit_sha = (await _run_git(["rev-parse", "HEAD"], cwd=repo_dir, env=env)).strip()
    return repo_dir, commit_sha


async def _sync_external_plugin(source: ArtifactSource, token: str | None, plugin_repo) -> SyncOutcome:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(source.repo_url, headers=headers)
            resp.raise_for_status()
            manifest = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise GitSyncError(f"Failed to fetch external plugin '{source.repo_url}': {exc}") from exc
    if not isinstance(manifest, dict):
        raise GitSyncError("External plugin manifest must be a JSON object")
    await plugin_repo.upsert_from_source(Plugin(namespace=source.namespace, name=str(manifest.get("name") or source.name), version=str(manifest.get("version", "1.0.0")), kind="external", description=str(manifest.get("description", "")), manifest=manifest, source_url=source.repo_url, source_id=source.id))
    return SyncOutcome(source=source.name, status="ok", plugins_synced=1)


def _parse_checkout(repo_dir: Path, source: ArtifactSource) -> ParsedArtifacts:
    try:
        return parse_repository(repo_dir, path_prefix=source.path_prefix, namespace=source.namespace)
    except ValueError as exc:
        raise GitSyncError(str(exc), status_code=422) from exc


async def _upsert_registry_rows(parsed: ParsedArtifacts, prov: dict, source: ArtifactSource, *, skill_repo, prompt_repo, plugin_repo) -> None:
    for skill in parsed.skills:
        await skill_repo.upsert_from_source(skill.model_copy(update=prov))
    for prompt in parsed.prompts:
        await prompt_repo.upsert_from_source(prompt.model_copy(update=prov))
    for plugin in parsed.plugins:
        await plugin_repo.upsert_from_source(plugin.model_copy(update={**prov, "source_url": source.repo_url}))


async def _publish_loops_and_agents(parsed: ParsedArtifacts, source: ArtifactSource, *, loop_repo, agent_def_repo) -> None:
    for loop in parsed.loops if loop_repo is not None else ():
        await loop_repo.publish_loop_version(normalize_loop_payload({**loop.definition, "namespace": loop.definition.get("namespace", source.namespace), "name": loop.name}))
    for agent in parsed.agents if agent_def_repo is not None else ():
        await agent_def_repo.upsert_agent_definition(agent.model_dump())


async def _sync_git_repo(source: ArtifactSource, token: str | None, *, skill_repo, prompt_repo, plugin_repo, mcp_server_repo, loop_repo, agent_def_repo=None) -> SyncOutcome:
    repo_dir, commit_sha = await _sync_git_workdir(source, token)
    parsed, report = _parse_checkout(repo_dir, source), SyncReport()
    prov = {"source_id": source.id, "source_commit_sha": commit_sha}
    await _upsert_registry_rows(parsed, prov, source, skill_repo=skill_repo, prompt_repo=prompt_repo, plugin_repo=plugin_repo)
    if mcp_server_repo is not None:
        await sync_mcp_servers(mcp_server_repo, parsed.mcp_servers, report)
    await _publish_loops_and_agents(parsed, source, loop_repo=loop_repo, agent_def_repo=agent_def_repo)
    report.deactivated = await deactivate_removed(source, parsed, skill_repo=skill_repo, prompt_repo=prompt_repo, plugin_repo=plugin_repo)
    return SyncOutcome(source=source.name, status="ok", commit_sha=commit_sha, skills_synced=len(parsed.skills), prompts_synced=len(parsed.prompts), plugins_synced=len(parsed.plugins),
                       mcp_servers_synced=len(parsed.mcp_servers) - len(report.refused), loops_synced=len(parsed.loops),
                       deactivated=report.deactivated, refused=report.refused, changed=report.changed)


async def sync_artifact_source(source: ArtifactSource, *, source_repo, skill_repo, prompt_repo, plugin_repo, mcp_server_repo=None, loop_repo=None, agent_def_repo=None) -> SyncOutcome:
    """Sync one ArtifactSource (git_repo or external_plugin) and persist its outcome."""
    try:
        token = await _resolve_token(source)
        outcome = await _sync_external_plugin(source, token, plugin_repo) if source.kind == "external_plugin" else await _sync_git_repo(source, token, skill_repo=skill_repo, prompt_repo=prompt_repo, plugin_repo=plugin_repo, mcp_server_repo=mcp_server_repo, loop_repo=loop_repo, agent_def_repo=agent_def_repo)
    except Exception as exc:
        await source_repo.record_sync_result(source.name, status="error", error=str(exc), namespace=source.namespace)
        if isinstance(exc, GitSyncError):
            raise
        raise GitSyncError(str(exc)) from exc
    await source_repo.record_sync_result(source.name, status="ok", commit_sha=outcome.commit_sha, error=None, namespace=source.namespace)
    return outcome
