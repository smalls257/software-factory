"""PI config detection and rendering: base URL, MCP servers, budgets, and the models/mcp JSON bodies."""

from __future__ import annotations

import json
import os
import subprocess

from factory import agent_workspace
from factory.engines.platform_servers import SERVERS, server_key
from factory.engines.submit_staging import SUBMIT_SERVER_NAME

from factory.agents.backends._pi_logging import logger

_PLATFORM_OWNED = {SUBMIT_SERVER_NAME, *(server_key(name) for name in SERVERS)}


CONTAINER_WORKSPACE = "/workspace/repo"


def _detect_base_url(env: dict) -> str | None:
    """Return normalized /v1 base URL for a custom chat-completions-compatible provider, or None."""
    url = env.get("PI_BASE_URL") or env.get("OPENAI_HOST") or env.get("OPENAI_BASE_URL")
    if not url:
        return None
    url = url.rstrip("/")
    return url if url.endswith("/v1") else url + "/v1"


def _detect_mcp_servers(env: dict) -> dict | None:
    """Parse FACTORY_MCP_SERVERS JSON env var → mcp.json mcpServers dict, or None."""
    raw = env.get("FACTORY_MCP_SERVERS")
    if not raw:
        return None
    try:
        servers = json.loads(raw)
        return servers if isinstance(servers, dict) and servers else None
    except json.JSONDecodeError:
        logger.warning("FACTORY_MCP_SERVERS is not valid JSON — skipping MCP config")
        return None


def _resolve_context_window(env: dict, model: str | None) -> int | None:
    """Read the provider's real context window from env, or None if unset.

    PI's model registry falls back to a hardcoded 128000 whenever a model
    definition omits contextWindow, so PI can hold a false belief about how
    much room it has and compact tens of thousands of tokens early. The real
    value must come from provider config data (the same env seam as
    OPENAI_HOST/PI_MODEL) — never a literal in code, since context window is
    model-specific data, not logic.
    """
    raw = env.get("PI_CONTEXT_WINDOW")
    if raw is None:
        # Absence is a legitimate state for every deployment that hasn't set
        # this yet — don't hard-fail, but surface the gap instead of letting
        # PI silently assume 128000.
        logger.warning(
            "PI_CONTEXT_WINDOW not set for model %s — PI will assume its "
            "built-in default of 128000, which may understate the real window",
            model,
        )
        return None
    try:
        value = int(raw)
    except ValueError:
        # A malformed value is a deterministic config error, not a runtime
        # condition to paper over — raise so it fails loud at config time.
        raise ValueError(f"PI_CONTEXT_WINDOW={raw!r} is not a valid integer")
    if value <= 0:
        raise ValueError(f"PI_CONTEXT_WINDOW={raw!r} must be a positive integer")
    return value


def _resolve_budget_int(env: dict, key: str, default: int) -> int:
    """Read a positive-int turn/wall budget from env, falling back to default.

    Mirrors _resolve_context_window's contract: an unset key is a normal
    deployment state (use the global default), but a malformed value is a
    deterministic config error that must fail loud at config time, not be
    silently coerced.
    """
    raw = env.get(key)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{key}={raw!r} is not a valid integer")
    if value <= 0:
        raise ValueError(f"{key}={raw!r} must be a positive integer")
    return value


def _models_json(
    base_url: str, api_key: str, model: str | None = None, context_window: int | None = None,
) -> str:
    # supportsUsageInStreaming: False exists to dodge a `stream_options`
    # request param some local hosts reject (see git history on this
    # block) — NOT because usage never arrives. Tracker #123's llama.cpp
    # provider fixed zero-token streaming and defaults this True, so the
    # flag is an env-controlled live experiment rather than a hardcoded
    # literal: flip PI_SUPPORTS_USAGE_IN_STREAMING=1 to test without a
    # code change, and instantly revert if the host rejects the request.
    supports_usage_in_streaming = os.environ.get("PI_SUPPORTS_USAGE_IN_STREAMING") == "1"
    provider: dict = {
        "baseUrl": base_url,
        "api": "openai-completions",
        "apiKey": api_key,
        "compat": {
            "supportsDeveloperRole": False,
            "supportsReasoningEffort": False,
            "supportsUsageInStreaming": supports_usage_in_streaming,
        },
    }
    # PI requires the model to be declared in the provider config;
    # set_model fails with "Model not found" if the id isn't listed here.
    if model:
        model_def: dict = {"id": model}
        if context_window is not None:
            model_def["contextWindow"] = context_window
        provider["models"] = [model_def]
    return json.dumps({"providers": {"custom": provider}}, indent=2)


def _mcp_json(servers: dict) -> str:
    return json.dumps({
        # "none": direct tools keep the contract's own name, the one the role prompt and the CLI engine
        # use. The adapter's default server prefix gave the model two names for one tool, and a live
        # coder that called the prompt's name looped until its turn budget ran out.
        # The proxy tool reaches every configured server, and `--tools` does not gate it (adapter
        # v2.4.0 registers it on its own). A run whose only server is the platform's submit server
        # offers no proxy: it would be a tool the agent was never given (Tier 2 caught it). The same
        # holds for the platform's own servers, whose tools are offered directly by name.
        "settings": {"toolPrefix": "none", "idleTimeout": 10, "disableProxyTool": set(servers) <= _PLATFORM_OWNED},
        "mcpServers": servers,
    }, indent=2)


def _remove_sandbox_files(container_id: str, paths: list[str]) -> None:
    """Delete what this agent staged; the shared container outlives it and holds credentials."""
    if not paths:
        return
    result = agent_workspace.exec_in_sandbox(container_id, ["rm", "-f", *paths], cwd=CONTAINER_WORKSPACE)
    if result.returncode != 0:
        logger.warning("Could not remove staged files %s: %s", paths, result.stderr.strip())


def _cleanup_pi_config(paths: list[str]) -> None:
    """Remove PI config files written before the run, respecting unix_user isolation."""
    from factory.isolation import get_isolation
    from factory.isolation.unix_user import UnixUserIsolation, AGENT_USER
    use_sudo = isinstance(get_isolation(), UnixUserIsolation)
    for path in paths:
        try:
            if use_sudo:
                subprocess.run(["sudo", "-u", AGENT_USER, "rm", "-f", path],
                               capture_output=True, timeout=5)
            else:
                os.unlink(path)
        except OSError:
            pass
