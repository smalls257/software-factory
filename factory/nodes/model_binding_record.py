"""The record of which model and provider a role ran on, and which layer chose each.

Prevents a Black Box: a precedence change between run credentials, agent profile
and catalog shows up in run metadata instead of staying invisible.
"""

from __future__ import annotations

from dataclasses import dataclass




@dataclass(frozen=True)
class ModelBinding:
    """The resolved model/provider for a role, and which layer supplied each.

    The sources are emitted by the merge that decides them. Recomputing them
    beside the merge would agree with it by construction and could never catch
    a precedence change — the defect this record exists to make visible.
    """
    env: dict[str, str]
    model: str | None
    provider: str | None
    model_source: str
    provider_source: str


_VALID_SOURCE_LABELS = frozenset({
    "catalog", "agent_profile", "run_provider_env", "config_provider_env",
    "pinned_provider", "unset",
})


def binding_record(
    env: dict[str, str],
    binding: ModelBinding,
    late_layers: list[tuple[str, dict[str, str]]] | None = None,
) -> dict[str, str | None]:
    """Describe the model/provider the subprocess actually received.

    `env` is the final env, not the resolver's output: the generic dispatch arm
    layers run credentials and node config on top of the binding, and
    a record echoing the resolver would name a model the node never ran on.
    `late_layers` are those post-resolver layers, in application order, so an
    override is attributed to the layer that made it rather than to the catalog.
    A misspelled label would otherwise land verbatim in run_steps.metadata and
    lie silently, so every label is checked against the declared set before use.
    """
    sources = {"PI_MODEL": binding.model_source, "PI_PROVIDER": binding.provider_source}
    for source, overrides in late_layers or []:
        if source not in _VALID_SOURCE_LABELS:
            raise ValueError(f"unknown model-binding source label: {source!r}")
        for key in sources:
            if overrides.get(key):
                sources[key] = source
    return {
        "resolved_model": env.get("PI_MODEL"),
        "resolved_provider": env.get("PI_PROVIDER"),
        "model_source": sources["PI_MODEL"] if env.get("PI_MODEL") else "unset",
        "provider_source": sources["PI_PROVIDER"] if env.get("PI_PROVIDER") else "unset",
    }
