"""Publishing kit agents without rewriting what an operator owns.

`reseed_kit_agent` is `INSERT ... ON CONFLICT (namespace, name, version) DO UPDATE`
over every column, including `model_binding` and `is_active`. Kit agents carry no
binding, so a plain upsert at boot would null an operator's binding and replace an
operator's own definition that reuses the same version number. Agents therefore
follow the loop rule: a version, once present, is never rewritten."""

from __future__ import annotations

import json

from ..models import AgentDefinition

CONTENT_KEYS = ("description", "prompt", "params", "skills", "output_contract", "execution_environment")


class KitItemConflict(Exception):
    """Reported verbatim as a sync problem; the item is left as the registry has it."""


async def publish_agent(repo, agent: AgentDefinition) -> None:
    stored = await repo.get_agent_definition(agent.name, agent.namespace, agent.version)
    if stored is not None:
        _require_same_content(agent, stored)
        return
    definition = agent.model_dump(exclude={"created_at", "updated_at"})
    latest = await repo.get_agent_definition(agent.name, agent.namespace)
    await repo.reseed_kit_agent({**definition, **_operator_choices(latest)})


def _operator_choices(latest: dict | None) -> dict:
    """An upgrade keeps the model, and the off switch, the operator set on the latest version."""
    if latest is None:
        return {}
    return {"model_binding": latest.get("model_binding"), "is_active": latest.get("is_active", True)}


def _require_same_content(agent: AgentDefinition, stored: dict) -> None:
    wanted = agent.model_dump()
    if any(_canonical(wanted[key]) != _canonical(stored.get(key)) for key in CONTENT_KEYS):
        raise KitItemConflict(f"agent {agent.name}@{agent.version} already exists with different content")


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, default=str)
