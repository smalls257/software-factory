"""Pure helpers for Pin runtime artifact injection, observer mode, and GHCR auth."""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import subprocess
from typing import Any

from factory.secrets.mcp_env import resolve_mcp_secrets

logger = logging.getLogger(__name__)
_ARTIFACT_MARKER = "<!-- resolved_artifacts -->"
_NON_REPO_URLS = frozenset({"none", "observer", "observer/none"})

# Test/injection seam matching node_executor.py so factory.composition keeps
# httpx out of its static import graph (.importlinter).
fetch_registry_token = None


def _render_skill(skill: dict[str, Any]) -> str:
    lines = [f"### Skill: {skill.get('name') or 'unnamed'}"]
    if desc := skill.get("description"):
        lines.append(str(desc))
    if tools := skill.get("tools"):
        lines.append(f"Allowed tools: {', '.join(str(t) for t in tools)}")
    if instructions := str(skill.get("instructions") or "").strip():
        lines.append(instructions)
    return "\n".join(lines)


def _render_prompt(prompt: dict[str, Any]) -> str:
    lines = [f"### Prompt: {prompt.get('name') or 'unnamed'}"]
    if desc := prompt.get("description"):
        lines.append(str(desc))
    if template := str(prompt.get("template") or "").strip():
        lines.append(template)
    return "\n".join(lines)


def _render_plugin(plugin: dict[str, Any]) -> str:
    desc = f": {plugin['description']}" if plugin.get("description") else ""
    return f"- {plugin.get('name') or 'unnamed'} (v{plugin.get('version') or '1.0.0'}, {plugin.get('kind') or 'git_bundle'}){desc}"


def _prompt_only(artifacts: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Artifacts with no files: rows synced before migration 053 have nothing to materialize, so text is all they have.

    Everything with files is loaded by the engine from disk (factory.artifact_materializer); repeating it
    here would hand the agent the same instructions twice, once enforced and once as prose.
    """
    return [a for a in artifacts or [] if isinstance(a, dict) and not a.get("files")]


def _artifact_sections(resolved_artifacts: dict[str, Any]) -> list[str]:
    sections: list[str] = []
    if skills := _prompt_only(resolved_artifacts.get("skills_docs")):
        sections.append("## Synced Skills\n\n" + "\n\n".join(_render_skill(s) for s in skills))
    if prompts := resolved_artifacts.get("prompts"):
        sections.append("## Synced Prompts\n\n" + "\n\n".join(_render_prompt(p) for p in prompts))
    if plugins := _prompt_only(resolved_artifacts.get("plugins")):
        sections.append("## Enabled Plugins\n" + "\n".join(_render_plugin(p) for p in plugins))
    return sections


def inject_resolved_artifacts_into_prompt(system_prompt: str | None, resolved_artifacts: dict[str, Any] | None) -> str | None:
    """Append synced skill Markdown instructions and plugin metadata cleanly."""
    if not isinstance(resolved_artifacts, dict) or (system_prompt and _ARTIFACT_MARKER in system_prompt):
        return system_prompt
    if not (sections := _artifact_sections(resolved_artifacts)):
        return system_prompt
    appendix = f"{_ARTIFACT_MARKER}\n" + "\n\n".join(sections)
    return f"{system_prompt.rstrip()}\n\n{appendix}" if system_prompt and system_prompt.strip() else appendix


def _normalize_mcp(entry: dict[str, Any], name: str = "") -> dict[str, Any]:
    if not entry.get("command") and not entry.get("url"):
        raise ValueError(f"MCP server {name or entry.get('name') or '(unnamed)'!r} has neither a command nor a URL, so nothing can start it")
    transport = str(entry.get("transport") or ("stdio" if entry.get("command") else "streamable_http"))
    if entry.get("command"):
        return {"transport": transport, "command": entry["command"], "args": [str(a) for a in (entry.get("args") or [])],
                "env": {str(k): str(v) for k, v in (entry.get("env_vars") or entry.get("env") or {}).items()}}
    return {"transport": transport, "url": entry.get("url"), "headers": {str(k): str(v) for k, v in (entry.get("headers") or {}).items()}}


def _iter_mcp_entries(raw_servers: Any) -> list[dict[str, Any]]:
    if isinstance(raw_servers, dict):
        return [{"name": k, **v} for k, v in raw_servers.items() if isinstance(v, dict)]
    return [s for s in raw_servers if isinstance(s, dict)] if isinstance(raw_servers, list) else []


def _plugin_mcp_map(plugin: Any) -> dict[str, Any]:
    manifest = plugin.get("manifest") if isinstance(plugin, dict) else None
    mcp_map = manifest.get("mcpServers") if isinstance(manifest, dict) else None
    return mcp_map if isinstance(mcp_map, dict) else {}


def extract_mcp_server_configs(resolved_artifacts: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Normalize resolved MCP server descriptors for FACTORY_MCP_SERVERS_JSON."""
    if not isinstance(resolved_artifacts, dict):
        return {}
    configs: dict[str, dict[str, Any]] = {}
    for srv in _iter_mcp_entries(resolved_artifacts.get("mcp_servers")):
        if name := str(srv.get("name") or "").strip():
            configs[name] = _normalize_mcp(srv, name)
    for plugin in resolved_artifacts.get("plugins") or []:
        for name, cfg in _plugin_mcp_map(plugin).items():
            if isinstance(cfg, dict) and str(name) not in configs:
                configs[str(name)] = _normalize_mcp(cfg, str(name))
    return dict(sorted(configs.items()))


def collect_closure_mcp_servers(closure: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Collect normalized MCP server configs across all nodes in a Pin closure."""
    if not isinstance(closure, dict):
        return {}
    merged: dict[str, dict[str, Any]] = {}
    for node in closure.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        merged.update(extract_mcp_server_configs((node.get("config") or {}).get("resolved_artifacts")))
        if node.get("kind") == "loop" and isinstance(node.get("closure"), dict):
            merged.update(collect_closure_mcp_servers(node["closure"]))
    return dict(sorted(merged.items()))


def inject_mcp_env(env: dict[str, str], mcp_servers: dict[str, Any]) -> dict[str, str]:
    """Attach FACTORY_MCP_SERVERS_JSON (and FACTORY_MCP_SERVERS) when mcp_servers is non-empty."""
    if not mcp_servers:
        return env
    mcp_json = json.dumps(resolve_mcp_secrets(mcp_servers), sort_keys=True)
    updated = {**env, "FACTORY_MCP_SERVERS_JSON": mcp_json}
    updated.setdefault("FACTORY_MCP_SERVERS", mcp_json)
    return updated


def is_observer_mode(execution_mode: str | None = None, closure: dict[str, Any] | None = None) -> bool:
    """Return True when execution_mode (or closure.execution_mode) is 'observer'."""
    if isinstance(execution_mode, str) and execution_mode.strip():
        return execution_mode.strip().lower() == "observer"
    closure_mode = (closure or {}).get("execution_mode") if isinstance(closure, dict) else None
    return isinstance(closure_mode, str) and closure_mode.strip().lower() == "observer"


def is_repo_absent_or_none(repo_url: str | None) -> bool:
    """Return True when RepoUrl is absent or a sentinel ('observer/none', 'none')."""
    return not repo_url or repo_url.strip().lower() in _NON_REPO_URLS


async def _fetch_token(orchestrator_url: str | None):
    ctx = {"orchestrator_url": orchestrator_url} if orchestrator_url else None
    if fetch_registry_token is not None:
        return await fetch_registry_token(ctx=ctx)
    return await importlib.import_module("factory.catalog_nodes._github_client").fetch_registry_token(ctx=ctx)


async def maybe_login_ghcr(image: str | None, orchestrator_url: str | None = None) -> bool:
    """Authenticate Docker to ghcr.io before launching a ghcr.io/ sandbox image."""
    if not image or not image.startswith("ghcr.io/"):
        return False
    cred = await _fetch_token(orchestrator_url)
    result = await asyncio.to_thread(
        subprocess.run, ["docker", "login", "ghcr.io", "-u", cred.username, "--password-stdin"],
        input=cred.token, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"docker login ghcr.io failed: {(result.stderr or '').replace(cred.token, '***').strip()}")
    logger.info("Authenticated docker registry ghcr.io", extra={"image": image, "username": cred.username})
    return True


_SLOT_PARAM_ALIASES = (("prod_health_url", "url"), ("deploy_workflow", "workflow"))


def _interpolate_bound_slots(merged: dict[str, Any], bound_params: dict[str, Any]) -> dict[str, Any]:
    out = dict(merged)
    for key, val in list(out.items()):
        if isinstance(val, str) and val.startswith("${") and val.endswith("}"):
            slot_key = val[2:-1]
            if slot_key in bound_params and bound_params[slot_key] is not None:
                out[key] = bound_params[slot_key]
    for slot_key, target_key in _SLOT_PARAM_ALIASES:
        cur = out.get(target_key)
        slot_val = bound_params.get(slot_key)
        if slot_val and (not cur or (isinstance(cur, str) and cur.startswith("${"))):
            out[target_key] = slot_val
    return out


def merge_bound_params(node_cfg: dict[str, Any], bound_params: dict[str, Any] | None) -> dict[str, Any]:
    """Merge run-level bound_params into action node_cfg['params'] dict, interpolating ${slot} values without clobbering agent ParamSchema lists."""
    if not bound_params or node_cfg.get("node_type") in ("agent", "evaluator"):
        return node_cfg
    existing = node_cfg.get("params")
    if existing is not None and not isinstance(existing, dict):
        return node_cfg
    merged = _interpolate_bound_slots({**bound_params, **(existing or {})}, bound_params)
    return {**node_cfg, "params": merged}
