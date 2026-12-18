"""Env variables a pinned provider record and its engine block produce for an agent.

Prevents a Silent Fallback: a provider that lacks the chosen engine's block is an Err
naming provider, engine and agent, never an env that quietly starts a different engine.
"""

from __future__ import annotations

from factory.engines.selection import (
    ENGINE_BIN_KEY, ENGINE_STAMP_KEY, PIN_PREDATES_ENGINE_STAMPING, engine_for_node, has_engine_stamp,
)
from factory.engines.types import EngineName
from factory.result import Err, Ok, Result

# An engine that launches an external binary cannot guess its name: the provider block must carry it.
_ENGINES_NEEDING_BIN = frozenset({"cli"})


def _model_context_window(provider: dict, model: str | None) -> int | None:
    """Per-model context window declared on provider.available_models, if any.

    Context window is a property of the MODEL, not the provider. Returns None (never a
    guessed number) when the model isn't listed, so the provider-level fallback stays.
    """
    if not model:
        return None
    for entry in provider.get("available_models") or []:
        if isinstance(entry, dict) and entry.get("id") == model:
            window = entry.get("context_window")
            return int(window) if window else None
    return None


def _env_from_provider_dict(provider: dict, model: str | None) -> dict[str, str]:
    """Build PI_* / OPENAI_* overrides from a provider record and selected model."""
    overrides: dict[str, str] = {}
    if model:
        overrides["PI_MODEL"] = model
    if agent_provider := provider.get("agent_provider"):
        overrides["PI_PROVIDER"] = str(agent_provider)
    for k, v in (provider.get("env_vars") or {}).items():
        overrides[str(k)] = str(v)
    if window := _model_context_window(provider, overrides.get("PI_MODEL")):
        overrides["PI_CONTEXT_WINDOW"] = str(window)
    return overrides


def pinned_provider_env(node_config: dict) -> Result[dict[str, str]]:
    """The env one agent node runs on, from its own pinned provider record, stamped with its engine."""
    provider = node_config.get("resolved_provider")
    if not isinstance(provider, dict) or not provider:
        name = node_config.get("node_name") or "<unnamed>"
        return Err(f"agent node {name!r} has no pinned provider (resolved_provider)")
    match engine_for_node(node_config):
        case Ok(engine):
            return _stamped_env(node_config, engine)
        case Err() as failure:
            return failure


def pin_requeue_hint(node_config: dict) -> str:
    """How an operator recovers from a pinned_provider_env Err: both pin generations are fixed by a requeue."""
    # A pinned provider with no engine stamp is the later of the two pin generations.
    if node_config.get("resolved_provider") and not has_engine_stamp(node_config):
        return PIN_PREDATES_ENGINE_STAMPING
    return "This run's pin predates provider pinning; requeue the task to cut a fresh pin."


def _stamped_env(node_config: dict, engine: EngineName) -> Result[dict[str, str]]:
    match engine_env(node_config, engine):
        case Ok(env):
            return Ok({**env, ENGINE_STAMP_KEY: engine})
        case Err() as failure:
            return failure


def engine_env(node_config: dict, engine: EngineName) -> Result[dict[str, str]]:
    """Common provider variables, then the chosen engine's block on top; Err when the provider lacks the block."""
    provider = node_config.get("resolved_provider") or {}
    block = (provider.get("engines") or {}).get(engine)
    node = node_config.get("node_name") or "<unnamed>"
    if not isinstance(block, dict):
        return Err(f"provider {provider.get('id')!r} does not serve engine {engine!r} (agent {node!r})")
    if engine in _ENGINES_NEEDING_BIN and not block.get("bin"):
        return Err(f"provider {provider.get('id')!r} has no 'bin' in its {engine!r} block (agent {node!r})")
    return Ok(_layered_engine_env(provider, block, node_config.get("model")))


def _layered_engine_env(provider: dict, block: dict, model: str | None) -> dict[str, str]:
    env: dict[str, str] = {"PI_MODEL": model} if model else {}
    if family := block.get("provider_family"):
        env["PI_PROVIDER"] = str(family)
    if binary := block.get("bin"):
        env[ENGINE_BIN_KEY] = str(binary)
    for variables in (provider.get("env_vars"), block.get("env_vars")):
        env.update({str(k): str(v) for k, v in (variables or {}).items()})
    if window := _model_context_window(provider, env.get("PI_MODEL")):
        env["PI_CONTEXT_WINDOW"] = str(window)
    return env
