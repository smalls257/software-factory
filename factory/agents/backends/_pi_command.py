"""PI launch command construction: local and sandboxed argv, model selection, and the RPC command stream."""

from __future__ import annotations

from factory import agent_workspace
from factory.engines.bash_bounds import bash_bounds_env

from factory.agents.backends._pi_config import (
    CONTAINER_WORKSPACE,
    _detect_base_url,
)


_FORWARDED_KEYS = {
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "PI_MODEL",
    "PI_PROVIDER",
    "PI_CONTEXT_WINDOW",
    "OPENAI_BASE_URL",
    # Provider URL the sandbox transport may need to tunnel to (private model host).
    "PI_BASE_URL",
    "OPENAI_HOST",
    "LANGFUSE_INIT_PROJECT_PUBLIC_KEY",
    "LANGFUSE_INIT_PROJECT_SECRET_KEY",
    "LANGFUSE_HOST",
    "LANGFUSE_INIT_SESSION_ID",
    # Extension output handoff — must use container-internal path when set
    "FACTORY_OUTPUT_FILE",
    # The bounded-bash extension refuses to load without these; pi then warns and keeps its own
    # unbounded bash, so a sandboxed run lost its bounds while every test still passed.
    *bash_bounds_env(),
}


# ── Command construction ──────────────────────────────────────────────────────

def _local_cmd(env: dict, isolation=None, *, system: str) -> list[str]:
    """Build the pi RPC command wrapped with the isolation strategy for this run."""
    from factory.isolation import get_isolation
    strategy = isolation if isolation is not None else get_isolation()
    return strategy.wrap_command(["pi", "--mode", "rpc", "--no-session", "--system-prompt", system])


def _container_cmd(container_id: str, env: dict, *, system: str) -> list[str]:
    """argv that runs PI in RPC mode inside the sandbox, whatever transport reaches it."""
    forwarded = {k: v for k, v in env.items() if k in _FORWARDED_KEYS}
    pi_cmd = ["pi", "--mode", "rpc", "--no-session", "--system-prompt", system]
    return agent_workspace.interactive_argv(container_id, pi_cmd, forwarded, CONTAINER_WORKSPACE)


# ── Model selection ───────────────────────────────────────────────────────────

def _detect_provider(env: dict) -> str | None:
    """The pi provider key a custom base URL maps to, or None to defer to PI_PROVIDER."""
    if _detect_base_url(env):
        # Custom base URL means a local/self-hosted provider; matches models.json entry.
        return "custom"
    return None


def _model_command(env: dict) -> dict | None:
    """Build set_model RPC command from env vars, or None to use PI's default."""
    # _detect_provider returns "custom" when a base URL is present, which must
    # match the key written to models.json. PI_PROVIDER (e.g. "local") is only
    # used as a fallback when no custom URL is configured.
    provider = _detect_provider(env) or env.get("PI_PROVIDER")
    model = env.get("PI_MODEL")
    if not provider:
        return None
    cmd: dict = {"type": "set_model", "provider": provider}
    if model:
        cmd["modelId"] = model
    return cmd


def _build_rpc_commands(task: str, env: dict) -> list[dict]:
    commands: list[dict] = []
    model_cmd = _model_command(env)
    if model_cmd:
        commands.append(model_cmd)
    commands.append({"type": "prompt", "message": task})
    return commands


def _build_invocation(
    container_id: str | None,
    workspace: str,
    env: dict,
    isolation=None,
    *,
    system: str,
) -> tuple[list[str], str | None, dict | None]:
    """Return (cmd, cwd, run_env) for subprocess launch."""
    if container_id:
        return _container_cmd(container_id, env, system=system), None, None
    # Always pin HOME=workspace so PI reads its .pi/ config dir from the
    # workspace regardless of isolation mode — isolates runs from each other
    # and lets us write models.json / mcp.json safely without touching
    # the real user's home directory.
    return _local_cmd(env, isolation, system=system), workspace, {**env, "HOME": workspace}
