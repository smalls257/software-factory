"""What a resync does to rows it did not just write: removals, refusals and transport changes.

Violation prevented: Silent Fallback. A skill deleted from the repo that stays active, or a
system server overwritten by a same-named repo entry, used to pass with a green sync. Every
such decision is now a named entry in the sync outcome.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .core.secret_view import env_literal_problem
from .git_sync_parsers import ParsedArtifacts, ParsedMcpServer
from .mcp_stdio_policy import stdio_command_problem
from .models import McpServer, McpTransport
from .models.artifact_models import ArtifactSource


@dataclass
class SyncReport:
    deactivated: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)


async def sync_mcp_servers(repo, servers: list[ParsedMcpServer], report: SyncReport) -> None:
    for srv in servers:
        await _sync_server(repo, srv, report)


async def _sync_server(repo, srv: ParsedMcpServer, report: SyncReport) -> None:
    if problem := _repo_entry_problem(srv):
        report.refused.append(f"mcp_server:{srv.name}: {problem}")
        return
    existing = await repo.get_by_name(srv.name)
    if existing is None:
        await repo.create(_new_server(srv))
    elif existing.is_system:
        # A repo entry must never repoint a platform server (its command runs in every sandbox).
        report.refused.append(f"mcp_server:{srv.name}")
    else:
        await _update_server(repo, existing, srv, report)


def _repo_entry_problem(srv: ParsedMcpServer) -> str | None:
    # The sync path skips the HTTP routes' guards, so it applies them itself: a literal secret stored
    # here reaches every pin closure, and a repo entry cannot name a command the operator never allowed.
    return env_literal_problem({**srv.env_vars, **srv.headers}) or _command_problem(srv)


def _command_problem(srv: ParsedMcpServer) -> str | None:
    return stdio_command_problem(srv.command, srv.args) if srv.transport == McpTransport.STDIO.value else None


def _new_server(srv: ParsedMcpServer) -> McpServer:
    return McpServer(name=srv.name, description=srv.description, transport=McpTransport(srv.transport), command=srv.command,
                     args=srv.args, env_vars=srv.env_vars, url=srv.url, headers=srv.headers)


async def _update_server(repo, existing: McpServer, srv: ParsedMcpServer, report: SyncReport) -> None:
    if existing.transport.value != srv.transport:
        report.changed.append(f"mcp_server:{srv.name} transport {existing.transport.value} -> {srv.transport}")
    await repo.update(srv.name, {"description": srv.description, "transport": srv.transport, "command": srv.command, "args": srv.args,
                                 "env_vars": srv.env_vars, "url": srv.url, "headers": srv.headers})


async def deactivate_removed(source: ArtifactSource, parsed: ParsedArtifacts, *, skill_repo, prompt_repo, plugin_repo) -> list[str]:
    """Switch off this source's artifacts that are no longer in its repo; return their `<kind>:<name>` labels."""
    ns, scope = source.namespace, {"namespace": source.namespace, "source_id": source.id}
    stale_skills = _absent(await skill_repo.list_all(is_active=True, **scope), parsed.skills)
    stale_prompts = _absent(await prompt_repo.list_all(is_active=True, **scope), parsed.prompts)
    stale_plugins = _absent(await plugin_repo.list_all(enabled=True, **scope), parsed.plugins)
    for name in stale_skills:
        await skill_repo.update(name, {"is_active": False}, namespace=ns)
    for name in stale_prompts:
        await prompt_repo.update(name, {"is_active": False}, namespace=ns)
    for name in stale_plugins:
        await plugin_repo.update(name, {"enabled": False}, namespace=ns)
    return [f"{kind}:{n}" for kind, names in (("skill", stale_skills), ("prompt", stale_prompts), ("plugin", stale_plugins)) for n in names]


def _absent(stored: list, parsed: list) -> list[str]:
    present = {p.name for p in parsed}
    return [row.name for row in stored if row.name not in present]
