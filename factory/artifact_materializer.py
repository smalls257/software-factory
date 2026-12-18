"""Attached skills and plugins as files the engine loads, outside the customer's repo.

Paper Tiger guard: "attached" used to mean a paragraph of prompt text. Each artifact's `files`
(C7) are written to a per-run directory and the engine is pointed at it, so the engine's own
loader sees what the author wrote and a tool restriction is enforced by flags, not prose.

Engine flags, recorded from `--help` on 2026-12-14 (nothing here is assumed from the review):
  pi (sandbox image and worker image):
    --skill <path>   "Load a skill file or directory (can be used multiple times)"; a directory is
                     scanned recursively for SKILL.md (pi docs/skills.md).
    -e, --extension <path> / --no-extensions: explicit -e paths still load with discovery off.
    pi has no plugin flag: a plugin's bundled `skills/` load through --skill, its MCP servers
    through the MCP config; everything else is returned as `unsupported_plugin_parts`.
  CLI engine (the binary's own `--help`):
    --plugin-dir <path>  "Load a plugin from a directory or .zip for this session only" (repeatable).
    There is no skill flag; skills sit in a synthetic per-run plugin's `skills/` directory so
    nothing is written to the operator's global skills folder.
The CLI engine runs only in local and Codespaces modes, so its files never go into a Docker sandbox.

Files live under the toolchain's artifact root (sandbox) or the OS temp dir (local), never in the workspace, so
`git add -A` in the commit node cannot publish them. The directory name is a digest of the
content, so a retry reuses it and a changed artifact never reuses stale files.
"""

from __future__ import annotations

import hashlib
import json
import logging
import posixpath
import re
import tempfile
from dataclasses import dataclass
from pathlib import PurePosixPath

from factory import agent_workspace
from factory.agents.tool_policy import NEUTRAL_TOOLS, UnknownToolError
from factory.engines.types import EngineToolchain

logger = logging.getLogger(__name__)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_PI_PLUGIN_PARTS = ("commands", "agents", "hooks", "output-styles")
_CLI_PLUGIN_MANIFEST = ".claude-plugin/plugin.json"


class ArtifactMaterializationError(UnknownToolError):
    """An attached artifact cannot be honored by the engine.

    Subclasses UnknownToolError so the runner already routes it as a node failure the loop can handle.
    """


@dataclass(frozen=True)
class MaterializedArtifacts:
    flags: list[str]
    unsupported_plugin_parts: list[str]


def materialize_artifacts(
    resolved_artifacts: dict | None, *, engine: str, container_id: str | None, toolchain: EngineToolchain,
) -> MaterializedArtifacts:
    """Write every skill and plugin that has files; return the engine flags that load them."""
    artifacts = resolved_artifacts or {}
    skills = _with_files(artifacts.get("skills_docs"))
    plugins = _with_files(artifacts.get("plugins"))
    for artifact in (*skills, *plugins):
        _check_artifact(artifact)
    if not skills and not plugins:
        return MaterializedArtifacts([], [])
    root = _run_root(container_id, engine, skills, plugins, toolchain.artifact_root)
    if engine == "pi":
        return _materialize_for_pi(root, container_id, skills, plugins)
    return _materialize_for_cli(root, container_id, skills, plugins)


def restrict_tools(agent_tools: list[str] | None, skills_docs: list[dict] | None) -> list[str] | None:
    """The agent's tools narrowed to what every attached skill allows; None means unrestricted."""
    allowed = None if agent_tools is None else list(agent_tools)
    for skill in skills_docs or []:
        declared = [_neutral(t) for t in skill.get("tools") or []]
        if not declared:
            continue
        allowed = declared if allowed is None else [t for t in allowed if t in declared]
        if not allowed:
            raise ArtifactMaterializationError(
                f"skill {skill.get('name')!r} allows {declared}, which leaves this agent no tool; "
                "an empty list would mean unrestricted, so the node is refused")
    return allowed


def _neutral(tool: str) -> str:
    lowered = str(tool).strip().lower()
    return lowered if lowered in NEUTRAL_TOOLS else str(tool).strip()


def _with_files(artifacts: list | None) -> list[dict]:
    found = []
    for artifact in artifacts or []:
        if isinstance(artifact, dict) and artifact.get("files"):
            found.append(artifact)
        elif isinstance(artifact, dict):
            logger.warning("Artifact %r has no files (synced before files existed); nothing to materialize", artifact.get("name"))
    return found


def _check_artifact(artifact: dict) -> None:
    name = str(artifact.get("name") or "")
    if not _SAFE_NAME.match(name):
        raise ArtifactMaterializationError(f"artifact name {name!r} is not a plain directory name")
    for entry in artifact["files"]:
        path = str(entry.get("path") or "")
        parts = PurePosixPath(path).parts
        if not path or "\\" in path or path.startswith("/") or ".." in parts or posixpath.normpath(path) != path:
            raise ArtifactMaterializationError(f"artifact {name!r} has a file path that leaves its directory: {path!r}")


def _run_root(container_id: str | None, engine: str, skills: list[dict], plugins: list[dict], artifact_root: str) -> str:
    payload = json.dumps([engine, [[a["name"], a["files"]] for a in (*skills, *plugins)]], sort_keys=True)
    digest = hashlib.sha256(payload.encode()).hexdigest()[:16]
    base = artifact_root if container_id else f"{tempfile.gettempdir()}/factory-artifacts"
    return f"{base}/{digest}"


def _write_files(container_id: str | None, directory: str, files: list[dict]) -> None:
    for entry in files:
        agent_workspace.write_sandbox_file(container_id, f"{directory}/{entry['path']}", entry["content"])


def _materialize_for_pi(root: str, container_id: str | None, skills: list[dict], plugins: list[dict]) -> MaterializedArtifacts:
    flags, unsupported = [], []
    for skill in skills:
        _write_files(container_id, f"{root}/skills/{skill['name']}", skill["files"])
    if skills:
        flags += ["--skill", f"{root}/skills"]
    for plugin in plugins:
        plugin_flags, parts = _plugin_for_pi(root, container_id, plugin)
        flags += plugin_flags
        unsupported += parts
    return MaterializedArtifacts(flags, unsupported)


def _plugin_for_pi(root: str, container_id: str | None, plugin: dict) -> tuple[list[str], list[str]]:
    name, files = plugin["name"], plugin["files"]
    has_skills = any(f["path"].startswith("skills/") for f in files)
    has_mcp = bool((plugin.get("manifest") or {}).get("mcpServers"))
    if not has_skills and not has_mcp:
        raise ArtifactMaterializationError(f"plugin {name!r} has no skills or MCP servers; pi cannot load anything from it")
    _write_files(container_id, f"{root}/plugins/{name}", files)
    unsupported = [f"{name}: {part}/" for part in _PI_PLUGIN_PARTS if any(f["path"].startswith(f"{part}/") for f in files)]
    return (["--skill", f"{root}/plugins/{name}/skills"] if has_skills else []), unsupported


def _materialize_for_cli(root: str, container_id: str | None, skills: list[dict], plugins: list[dict]) -> MaterializedArtifacts:
    flags = []
    if skills:
        for skill in skills:
            _write_files(container_id, f"{root}/skills-plugin/skills/{skill['name']}", skill["files"])
        manifest = json.dumps({"name": "factory-skills", "description": "Skills attached to this agent"})
        agent_workspace.write_sandbox_file(container_id, f"{root}/skills-plugin/{_CLI_PLUGIN_MANIFEST}", manifest)
        flags += ["--plugin-dir", f"{root}/skills-plugin"]
    for plugin in plugins:
        _write_files(container_id, f"{root}/plugins/{plugin['name']}", plugin["files"])
        _ensure_cli_manifest(container_id, f"{root}/plugins/{plugin['name']}", plugin)
        flags += ["--plugin-dir", f"{root}/plugins/{plugin['name']}"]
    return MaterializedArtifacts(flags, [])


def _ensure_cli_manifest(container_id: str | None, directory: str, plugin: dict) -> None:
    if any(f["path"] == _CLI_PLUGIN_MANIFEST for f in plugin["files"]):
        return
    manifest = {"name": plugin["name"], **{k: v for k, v in (plugin.get("manifest") or {}).items() if k != "mcpServers"}}
    agent_workspace.write_sandbox_file(container_id, f"{directory}/{_CLI_PLUGIN_MANIFEST}", json.dumps(manifest))
