"""Environment sanitization, ambient Enterprise SSO guardrails, and flags for the CLI engine.

Buffer principle: prevents Silent Fallback when a worker container carries an
empty or stale `ANTHROPIC_API_KEY` that would override the target Codespace's
or developer machine's Enterprise SSO login (the CLI's own login command).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from factory.agents.tool_policy import engine_tool_flags
from factory.engines import platform_servers
from factory.engines.selection import env_selects_cli
from factory.engines.bash_bounds import PI_BOUNDS_ENV_KEYS, cli_settings_fragment

_IGNORED_MODELS = frozenset({"", "default", "ambient"})
_SANDBOX_FORWARDED_KEYS = frozenset({
    "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_API_KEY",
    "PI_MODEL", "PI_PROVIDER", "PI_MAX_TURNS", "FACTORY_AUTH_MODE", "FACTORY_AGENT_BACKEND",
    "FACTORY_EXECUTION_MODE", "FACTORY_WORKSPACE_READONLY", "FACTORY_OUTPUT_FILE",
    "LANGFUSE_HOST", "LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_INIT_PROJECT_PUBLIC_KEY",
    "LANGFUSE_INIT_SESSION_ID", "GITHUB_TOKEN",
    *PI_BOUNDS_ENV_KEYS,
})


def is_ambient_sso_mode(env: Mapping[str, Any] | None) -> bool:
    """Return True when the CLI engine must rely on ambient Enterprise SSO login."""
    if not env or str(env.get("CLAUDE_CODE_USE_API_KEY") or "").strip() == "1":
        return False
    auth_mode = str(env.get("FACTORY_AUTH_MODE") or "").strip().lower()
    return auth_mode == "ambient_sso" or env_selects_cli(env)


def sanitize_cli_env(env: Mapping[str, Any] | None) -> dict[str, str]:
    """Copy env and strip `ANTHROPIC_API_KEY` whenever ambient SSO is active or key is blank."""
    cleaned = {str(k): str(v) for k, v in (env or {}).items() if v is not None}
    raw_key = cleaned.get("ANTHROPIC_API_KEY", "")
    if is_ambient_sso_mode(cleaned) or ("ANTHROPIC_API_KEY" in cleaned and not raw_key.strip()):
        cleaned.pop("ANTHROPIC_API_KEY", None)
    return cleaned


def forwarded_sandbox_env(env: Mapping[str, Any] | None) -> dict[str, str]:
    """Return sanitized env subset forwarded across `docker exec` / `gh codespace ssh`."""
    cleaned = sanitize_cli_env(env)
    return {k: v for k, v in cleaned.items() if k in _SANDBOX_FORWARDED_KEYS}


def resolve_model_flags(env: Mapping[str, Any] | None) -> list[str]:
    """Map `PI_MODEL` (e.g. `sonnet`, `opus`, `haiku`, or full ID) to `--model`."""
    if not env:
        return []
    model = str(env.get("PI_MODEL") or env.get("CLAUDE_MODEL") or "").strip()
    return [] if model.lower() in _IGNORED_MODELS else ["--model", model]


def is_readonly_mode(env: Mapping[str, Any] | None, *, role_readonly: bool = False) -> bool:
    """Return True when the run or role forbids mutating workspace files."""
    if role_readonly or not env:
        return role_readonly
    if str(env.get("FACTORY_WORKSPACE_READONLY") or "").strip() == "1":
        return True
    return str(env.get("FACTORY_EXECUTION_MODE") or "").strip().lower() == "observer"


def resolve_tool_and_permission_flags(
    env: Mapping[str, Any] | None, *, role_readonly: bool = False, tools: list[str] | None = None,
) -> list[str]:
    """Build non-interactive permission flags plus the tool allow and disallow lists."""
    readonly = is_readonly_mode(env, role_readonly=role_readonly)
    flags = engine_tool_flags(tools, readonly=readonly, engine="cli")
    return ["--permission-mode", "bypassPermissions", *_with_platform_servers_allowed(flags, env or {})]


def _with_platform_servers_allowed(flags: list[str], env: Mapping[str, Any]) -> list[str]:
    # A granted platform server is allowed as a whole, as the submit server is: its tools are the platform's.
    granted = [f"mcp__{platform_servers.server_key(name)}" for name in platform_servers.granted_servers(dict(env))]
    if not granted or "--allowedTools" not in flags:
        return flags
    at = flags.index("--allowedTools") + 1
    return [*flags[:at], ",".join([flags[at], *granted]), *flags[at + 1:]]


def resolve_positive_int(env: Mapping[str, Any] | None, key: str, default: int) -> int:
    """Parse a positive integer budget from `env`, raising on malformed config."""
    raw = (env or {}).get(key)
    if raw is None or str(raw).strip() == "":
        return default
    value = int(str(raw).strip())
    if value <= 0:
        raise ValueError(f"{key}={raw!r} must be a positive integer")
    return value


def _normalize_org_mcp_entry(entry: dict[str, Any]) -> dict[str, Any]:
    transport = str(entry.get("transport") or entry.get("type") or "").strip().lower()
    if entry.get("command"):
        env_map = entry.get("env") or entry.get("env_vars") or {}
        return {
            "type": "stdio", "command": str(entry["command"]),
            "args": [str(a) for a in (entry.get("args") or [])],
            "env": {str(k): str(v) for k, v in env_map.items()},
        }
    mcp_type = "sse" if transport == "sse" else "http"
    headers = {str(k): str(v) for k, v in (entry.get("headers") or {}).items()}
    return {"type": mcp_type, "url": str(entry.get("url") or ""), **({"headers": headers} if headers else {})}


def parse_org_mcp_servers(env: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Parse Org Registry `FACTORY_MCP_SERVERS_JSON` into the CLI's `--mcp-config` entries."""
    raw = str((env or {}).get("FACTORY_MCP_SERVERS_JSON") or (env or {}).get("FACTORY_MCP_SERVERS") or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"FACTORY_MCP_SERVERS_JSON is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"FACTORY_MCP_SERVERS_JSON must be a JSON object, got {type(parsed).__name__}")
    return {str(name): _normalize_org_mcp_entry(cfg) for name, cfg in parsed.items() if isinstance(cfg, dict)}


# The CLI defers MCP tools behind its tool-search tool, which `--tools` never grants, so the model
# saw only an uncallable placeholder and spent its turns on it instead of submitting (run de1c56cf:
# 45 placeholder calls, then max_turns). Every granted tool must be callable from the first turn.
CLI_TOOLS_OFFERED_UP_FRONT = {"ENABLE_TOOL_SEARCH": "false"}


def cli_settings_flags() -> list[str]:
    """Bound the CLI's bash tool (a hung command burns the attempt) and offer every granted tool up front."""
    fragment = cli_settings_fragment()
    fragment["env"] = {**fragment["env"], **CLI_TOOLS_OFFERED_UP_FRONT}
    return ["--settings", json.dumps(fragment, sort_keys=True)]


def build_cli_argv(
    *, engine_bin: str, system_prompt: str, task_prompt: str, clean_env: Mapping[str, str],
    max_turns: int, mcp_path: str | None = None, extra_flags: list[str] | None = None,
    terminal_tool_name: str | None = None, role_readonly: bool = False,
    tools: list[str] | None = None,
) -> list[str]:
    """Assemble the full `<bin> -p --output-format stream-json --verbose` argv."""
    cmd = [engine_bin, "-p", task_prompt, "--output-format", "stream-json", "--verbose", "--max-turns", str(max_turns)]
    cmd.extend(resolve_tool_and_permission_flags(clean_env, role_readonly=role_readonly, tools=tools))
    cmd.extend(resolve_model_flags(clean_env))
    cmd.extend(cli_settings_flags())
    sys_text = system_prompt.strip()
    if terminal_tool_name:
        hint = f"Call the `{terminal_tool_name}` tool (`mcp__factory_submit__{terminal_tool_name}`) to submit your final report."
        sys_text = f"{sys_text}\n\n{hint}" if sys_text else hint
    if sys_text:
        cmd.extend(["--append-system-prompt", sys_text])
    if mcp_path:
        # Only the servers the run staged: a user's own MCP config must not add tools to the agent.
        cmd.extend(["--mcp-config", mcp_path, "--strict-mcp-config"])
    if extra_flags:
        cmd.extend(extra_flags)
    return cmd
