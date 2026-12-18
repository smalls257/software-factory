"""Platform MCP servers an agent definition is granted, staged the one way both engines load them.

Violation prevented: Paper Tiger. S14 deleted the pi-only reviewer extension, and with it the
`get_diff`/`get_log` tools `pull_request_reviewer@1` tells its model to call; the review ran and
asked for help because no tool returned the diff. A granted server is now a contract fact
(`AgentContract.platform_servers`), carried to the backends in the plan's env as the submit file is,
and staged like the submit server, so `pi` and `cli` offer the same tools (Shield: one source).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from factory.engines.types import EngineToolchain

PLATFORM_SERVERS_ENV = "FACTORY_PLATFORM_SERVERS"
REVIEW_GIT = "review_git"
_STAGING_DIR = ".factory-platform"
_SOURCES = Path(__file__).resolve().parents[1] / "mcp_servers"

WriteFile = Callable[[str, str], None]


@dataclass(frozen=True)
class PlatformServer:
    source: Path
    tools: tuple[str, ...]
    # The env var naming the repository the server reads; the backend fills in the workspace path.
    repo_env: str


SERVERS: dict[str, PlatformServer] = {
    REVIEW_GIT: PlatformServer(_SOURCES / "review_git_mcp.py", ("get_diff", "get_log"), "FACTORY_REVIEW_REPO"),
}


def server_key(name: str) -> str:
    """The MCP server name the engines register; the CLI spells its tools `mcp__<key>__<tool>`."""
    return f"factory_{name}"


def granted_servers(env: dict) -> tuple[str, ...]:
    """The platform servers the launch plan granted this run, read back from its env."""
    names = tuple(name for name in (env.get(PLATFORM_SERVERS_ENV) or "").split(",") if name)
    unknown = [name for name in names if name not in SERVERS]
    if unknown:
        raise ValueError(f"{PLATFORM_SERVERS_ENV} names platform servers this worker does not have: {unknown}")
    return names


def tool_names(names: tuple[str, ...]) -> list[str]:
    return [tool for name in names for tool in SERVERS[name].tools]


def stage_platform_servers(
    names: tuple[str, ...], toolchain: EngineToolchain, write_file: WriteFile, repo_dir: str, *, python: str = "python3",
) -> dict[str, dict]:
    """Write each granted server into the sandbox and return the engine entries, keyed by server name."""
    entries = {}
    for name in names:
        server = SERVERS[name]
        source = server.source.read_text(encoding="utf-8")
        script_path = _script_path(name, source, toolchain)
        write_file(script_path, source)
        entries[server_key(name)] = {"type": "stdio", "command": python, "args": [script_path], "env": {server.repo_env: repo_dir}}
    return entries


def _script_path(name: str, source: str, toolchain: EngineToolchain) -> str:
    # Keyed by content so a stale copy from an older worker image is never reused.
    key = hashlib.sha256(source.encode()).hexdigest()[:10]
    return f"{toolchain.home.rstrip('/')}/{_STAGING_DIR}/{name}_mcp_{key}.py"
