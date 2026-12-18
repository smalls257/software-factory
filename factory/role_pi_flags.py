"""PI command-line flags and environment derived from a role's config.

Prevents a Leaky Narrative: callers hand over the role config and get flags back,
instead of knowing which extension, tool allow-list and MCP adapter flags combine.
"""

from __future__ import annotations

import os
from pathlib import Path

from factory.agents.backends.pi import CONTAINER_WORKSPACE
from factory.agents.tool_policy import engine_tool_flags
from factory.locked_paths import readonly_paths

_MCP_GATEWAY_TOOL = "mcp"  # tool the pi MCP adapter registers; recorded from its index.ts (v2.4.0)
_REPO_ROOT = Path(__file__).parent.parent  # software-factory-worktree/


def _pi_flags_and_env(
    role_cfg: dict, workspace: str, container_id: str | None = None
) -> tuple[list[str], dict]:
    """Build CLI flags and env vars for PI from the role config."""
    flags = _extension_flags(role_cfg)
    whole_workspace_readonly = "." in readonly_paths(role_cfg.get("readonly"))
    flags += engine_tool_flags(role_cfg.get("pi_tools"), readonly=whole_workspace_readonly, engine="pi")
    flags = _with_mcp_gateway_tool(flags, role_cfg.get("pi_mcp_adapter"))

    extra_env: dict = {}
    output_file = role_cfg.get("output_file")
    if output_file:
        # In a sandbox the extension writes inside it, so use the sandbox's
        # workspace path; the output is read back through the sandbox port.
        base = CONTAINER_WORKSPACE if container_id else workspace
        extra_env["FACTORY_OUTPUT_FILE"] = os.path.join(base, output_file)

    return flags, extra_env


def _extension_flags(role_cfg: dict) -> list[str]:
    """The role extension, plus the MCP adapter when `--no-extensions` would otherwise hide it.

    Black Box guard: with discovery off the adapter is silently absent, the agent sees no MCP
    tools and nothing says why.
    """
    ext = role_cfg.get("pi_extension")
    if not ext:
        return []
    adapter = role_cfg.get("pi_mcp_adapter")
    return ["--no-extensions", "-e", str(_REPO_ROOT / ext), *(["-e", adapter] if adapter else [])]


def _with_mcp_gateway_tool(flags: list[str], adapter: str | None) -> list[str]:
    """`--tools` is an allow-list for extension tools too, so the adapter's gateway tool must be on it."""
    if not adapter or "--tools" not in flags:
        return flags
    at = flags.index("--tools") + 1
    return [*flags[:at], f"{flags[at]},{_MCP_GATEWAY_TOOL}", *flags[at + 1:]]


def _env_for_fake_model(fake_model_url: str | None) -> dict:
    """Build a minimal env pointing PI at the fake model server."""
    env = dict(os.environ)
    env.setdefault("FACTORY_ISOLATION", "none")
    if fake_model_url:
        env["PI_BASE_URL"] = fake_model_url
        env.setdefault("PI_MODEL", "fake-model")
        env.setdefault("OPENAI_API_KEY", "fake-key")
    return env
