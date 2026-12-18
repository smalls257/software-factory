"""Pure filesystem parser for Git-backed artifact repositories (Buffer: zero I/O outside root)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .artifact_files import read_artifact_files
from .models import AgentDefinition
from .models.artifact_models import Plugin, Prompt, Skill

_TRANSPORT_MAP = {"stdio": "stdio", "sse": "sse", "http": "streamable_http", "streamable_http": "streamable_http", "streamable-http": "streamable_http"}


@dataclass(frozen=True)
class ParsedMcpServer:
    name: str; description: str; transport: str; command: str | None
    args: list[str]; env_vars: dict[str, str]; url: str | None; headers: dict[str, str]; source_path: str


@dataclass(frozen=True)
class ParsedLoop:
    name: str; definition: dict[str, Any]; source_path: str


@dataclass
class ParsedArtifacts:
    skills: list[Skill] = field(default_factory=list)
    prompts: list[Prompt] = field(default_factory=list)
    plugins: list[Plugin] = field(default_factory=list)
    mcp_servers: list[ParsedMcpServer] = field(default_factory=list)
    loops: list[ParsedLoop] = field(default_factory=list)
    agents: list[AgentDefinition] = field(default_factory=list)


def parse_frontmatter(text: str, rel_path: str) -> tuple[dict[str, Any], str]:
    """Split optional YAML frontmatter (`---`) from a Markdown body."""
    stripped = text.lstrip("\ufeff")
    if not stripped.startswith("---"):
        return {}, stripped.strip()
    lines = stripped.splitlines()
    end_idx = next((i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
    if end_idx is None:
        raise ValueError(f"Unterminated YAML frontmatter in {rel_path}")
    try:
        meta = yaml.safe_load("\n".join(lines[1:end_idx])) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML frontmatter in {rel_path}: {exc}") from exc
    if not isinstance(meta, dict):
        raise ValueError(f"Frontmatter in {rel_path} must be a YAML mapping")
    return meta, "\n".join(lines[end_idx + 1 :]).strip()


def _resolve_scan_root(repo_root: Path, path_prefix: str) -> Path:
    base, clean = repo_root.resolve(), path_prefix.strip().strip("/")
    scan_root = (base / clean).resolve() if clean else base
    if scan_root != base and base not in scan_root.parents:
        raise ValueError(f"path_prefix escapes repository root: {path_prefix!r}")
    if not scan_root.is_dir():
        raise ValueError(f"path_prefix directory not found: {path_prefix!r}")
    return scan_root


def _load_json_dict(path: Path, rel_path: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON in {rel_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"JSON root in {rel_path} must be an object")
    return data


def _rel_posix(repo_root: Path, path: Path) -> str:
    return path.resolve().relative_to(repo_root.resolve()).as_posix()


def _extract_skills(repo_root: Path, scan_root: Path, namespace: str) -> list[Skill]:
    files = sorted({p for pat in ("skills/*/SKILL.md", ".agents/skills/*/SKILL.md") for p in scan_root.glob(pat) if p.is_file()})
    skills: list[Skill] = []
    for path in files:
        rel, (meta, body) = _rel_posix(repo_root, path), parse_frontmatter(path.read_text(encoding="utf-8"), _rel_posix(repo_root, path))
        raw_tools = meta.get("tools") if "tools" in meta else meta.get("allowed-tools", [])
        tools = [t.strip() for t in raw_tools.split(",")] if isinstance(raw_tools, str) else list(raw_tools or [])
        skills.append(Skill(namespace=namespace, name=str(meta.get("name") or path.parent.name), version=int(meta.get("version", 1)),
                            description=str(meta.get("description", "")), instructions=body, tools=tools,
                            tags=[str(t) for t in (meta.get("tags") or [])], source_path=rel,
                            files=read_artifact_files(path.parent, label=f"skill '{meta.get('name') or path.parent.name}'")))
    return skills


def _extract_prompts(repo_root: Path, scan_root: Path, namespace: str) -> list[Prompt]:
    prompts_dir = scan_root / "prompts"
    if not prompts_dir.is_dir():
        return []
    prompts: list[Prompt] = []
    for path in sorted(p for p in prompts_dir.rglob("*.md") if p.is_file()):
        rel = _rel_posix(repo_root, path)
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"), rel)
        params = meta.get("parameters") if "parameters" in meta else meta.get("params", [])
        prompts.append(Prompt(namespace=namespace, name=str(meta.get("name") or path.relative_to(prompts_dir).with_suffix("").as_posix()),
                              version=int(meta.get("version", 1)), description=str(meta.get("description", "")), template=body,
                              parameters=list(params or []), tags=[str(t) for t in (meta.get("tags") or [])], source_path=rel))
    return prompts


def _normalize_mcp_entry(name: str, cfg: dict[str, Any], rel_path: str) -> ParsedMcpServer:
    raw_t = cfg.get("transport") or cfg.get("type") or ("stdio" if cfg.get("command") else ("streamable_http" if cfg.get("url") else ""))
    transport = _TRANSPORT_MAP.get(str(raw_t).lower())
    if not transport:
        raise ValueError(f"Unsupported MCP transport {raw_t!r} for '{name}' in {rel_path}")
    return ParsedMcpServer(name=name, description=str(cfg.get("description", "")), transport=transport, command=cfg.get("command"),
                           args=[str(a) for a in (cfg.get("args") or [])],
                           env_vars={str(k): str(v) for k, v in (cfg.get("env_vars") or cfg.get("env") or {}).items()},
                           url=cfg.get("url"), headers={str(k): str(v) for k, v in (cfg.get("headers") or {}).items()}, source_path=rel_path)


def _extract_mcps(repo_root: Path, scan_root: Path) -> list[ParsedMcpServer]:
    files = ([scan_root / ".mcp.json"] if (scan_root / ".mcp.json").is_file() else [])
    if (scan_root / "mcps").is_dir():
        files.extend(sorted(p for p in (scan_root / "mcps").glob("*.json") if p.is_file()))
    servers: list[ParsedMcpServer] = []
    for path in files:
        rel, data = _rel_posix(repo_root, path), _load_json_dict(path, _rel_posix(repo_root, path))
        if isinstance(mcp_map := data.get("mcpServers"), dict):
            for srv_name, cfg in mcp_map.items():
                if not isinstance(cfg, dict):
                    raise ValueError(f"Invalid MCP server config '{srv_name}' in {rel}")
                servers.append(_normalize_mcp_entry(str(srv_name), cfg, rel))
        else:
            servers.append(_normalize_mcp_entry(str(data.get("name") or path.stem), data, rel))
    return servers


def _extract_plugins(repo_root: Path, scan_root: Path, namespace: str) -> list[Plugin]:
    candidates = [scan_root / ".claude-plugin" / "plugin.json", scan_root / "factory-plugin.json",
                  *scan_root.glob("plugins/*/plugin.json"), *scan_root.glob("plugins/*/.claude-plugin/plugin.json")]
    plugins: list[Plugin] = []
    for path in sorted({p.resolve() for p in candidates if p.is_file()}):
        rel, manifest = _rel_posix(repo_root, path), _load_json_dict(path, _rel_posix(repo_root, path))
        plugin_root = path.parent.parent if path.parent.name == ".claude-plugin" else path.parent
        name = str(manifest.get("name") or plugin_root.name)
        plugins.append(Plugin(namespace=namespace, name=name, version=str(manifest.get("version", "1.0.0")),
                              kind="git_bundle", description=str(manifest.get("description", "")), manifest=manifest, source_path=rel,
                              files=read_artifact_files(plugin_root, label=f"plugin '{name}'")))
    return plugins


def _extract_loops(repo_root: Path, scan_root: Path) -> list[ParsedLoop]:
    loops_dir = scan_root / "loops"
    return [] if not loops_dir.is_dir() else [ParsedLoop(
        name=str((data := _load_json_dict(p, rel := _rel_posix(repo_root, p))).get("name") or p.stem), definition=data, source_path=rel)
        for p in sorted(p for p in loops_dir.glob("*.json") if p.is_file())]


def _extract_agents(repo_root: Path, scan_root: Path, namespace: str) -> list[AgentDefinition]:
    agents_dir = scan_root / "agents"
    return [] if not agents_dir.is_dir() else [_normalize_agent(
        _load_json_dict(p, rel := _rel_posix(repo_root, p)), p.stem, namespace, rel)
        for p in sorted(p for p in agents_dir.glob("*.json") if p.is_file())]


def _agent_prompt(data: dict[str, Any]) -> dict[str, Any] | None:
    prompt = {"system": data["prompt"]} if isinstance(data.get("prompt"), str) else data.get("prompt")
    if prompt is None and ("system_prompt" in data or "task_prompt_template" in data):
        prompt = {"system": data.get("system_prompt"), "task_template": data.get("task_prompt_template")}
    return prompt if isinstance(prompt, dict) else None


def _agent_skills(data: dict[str, Any]) -> dict[str, Any] | None:
    raw = data.get("skills")
    skills = {"names": [str(s) for s in raw]} if isinstance(raw, list) else (dict(raw) if isinstance(raw, dict) else None)
    for key in ("mcp_servers", "prompts", "plugins"):
        if data.get(key) is not None:
            skills = {**(skills or {}), key: skills[key] if skills and key in skills else data[key]}
    return skills


def _normalize_agent(data: dict[str, Any], default_name: str, namespace: str, rel: str) -> AgentDefinition:
    mb = data.get("model_binding") or ({"model": data.get("model"), "provider_id": data.get("provider_id")} if ("model" in data or "provider_id" in data) else None)
    dict_or_none = lambda k: data.get(k) if isinstance(data.get(k), dict) else None
    return AgentDefinition(
        namespace=str(data.get("namespace") or namespace), name=str(data.get("name") or default_name), version=int(data.get("version", 1)),
        description=str(data.get("description", "")), prompt=_agent_prompt(data), params=data.get("params") if isinstance(data.get("params"), list) else None,
        model_binding=mb if isinstance(mb, dict) else None, skills=_agent_skills(data), output_contract=dict_or_none("output_contract"),
        execution_environment=dict_or_none("execution_environment"), derived_from=dict_or_none("derived_from") or {"git_source_path": rel},
        is_active=bool(data.get("is_active", True)))


def parse_repository(repo_root: Path, path_prefix: str = "", namespace: str = "local") -> ParsedArtifacts:
    """Parse skills, prompts, MCP configs, plugins, loops, and agents from a checked-out repo."""
    sr = _resolve_scan_root(repo_root, path_prefix)
    return ParsedArtifacts(
        skills=_extract_skills(repo_root, sr, namespace), prompts=_extract_prompts(repo_root, sr, namespace),
        plugins=_extract_plugins(repo_root, sr, namespace), mcp_servers=_extract_mcps(repo_root, sr),
        loops=_extract_loops(repo_root, sr), agents=_extract_agents(repo_root, sr, namespace),
    )
