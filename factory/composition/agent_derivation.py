"""Derive one Agent definition from the three representations it absorbs.

Pure: dicts in, dict out. No file reads, no HTTP, no database — the caller does
I/O and passes the results in. Derivation logic that needed a network to be
tested would be the Infected Core this design exists to avoid.

Precedence is transcribed from the live runtime, not chosen:
factory/nodes/_shared.py:254-260 merges catalog_env_overrides last, so the
catalog's model binding wins over the agent profile's. The recipe file wins for
prompts, because every seeded agent node carries a function_ref and therefore
never reaches _run_generic_agent, the only reader of the catalog's prompt copy.
"""

import json


def derive_agent_definition(
    role_name: str,
    recipe: dict,
    role_config: dict,
    catalog_node: dict | None,
    agent_profile: dict | None,
) -> dict:
    """One Agent definition, shaped for PostgresAgentDefinitionRepository.upsert."""
    return {
        "namespace": "local",
        "name": role_name,
        "version": 1,
        "description": recipe.get("description", ""),
        "prompt": _prompt(recipe),
        "params": recipe.get("parameters") or None,
        "model_binding": _model_binding(catalog_node, agent_profile),
        "skills": _skills(role_config),
        "output_contract": _output_contract(role_config),
        "execution_environment": _execution_environment(role_config),
        "derived_from": _provenance(role_name, catalog_node, agent_profile),
    }


def canonical_json(definition: dict) -> str:
    """One deterministic serialization of a definition — slice 4 hashes this.

    Sorted keys and a fixed separator, so a reordered YAML file does not change
    the identity of the agent it describes.

    `derived_from` is excluded: it records which older representations this row
    was copied out of, which is provenance about the row, not content of the
    agent. Two definitions describing the same agent must share an identity even
    if one was hand-authored and the other imported — otherwise the legacy
    import would give every agent a second, unequal identity for no behavioural
    reason. Database facts (id, created_at, updated_at, is_active) are excluded
    for the same reason: a wall-clock value inside the hashed form would make
    every re-derivation a new identity and defeat content-addressing entirely.
    """
    content = {k: v for k, v in definition.items() if k not in _NON_CONTENT_KEYS}
    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


_NON_CONTENT_KEYS = frozenset(
    {"derived_from", "id", "created_at", "updated_at", "is_active"}
)


def _prompt(recipe: dict) -> dict | None:
    system = recipe.get("instructions")
    if system is None:
        return None
    # None, not "", for a recipe with no task template: 5 of 9 recipes take
    # their task text from a runtime message instead, and the two cases must
    # stay distinguishable.
    return {"system": system, "task_template": recipe.get("prompt")}


def _model_binding(catalog_node: dict | None, agent_profile: dict | None) -> dict | None:
    """Catalog first — it is the last writer in build_role_env's merge.

    max_tokens comes only from the profile: the catalog carried a copy once and
    019_drop_timeout_max_tokens.sql removed it as never-read. The profile's copy
    is still the operator-set value for the agent, so the definition carries it even though
    the orchestrator subprocess executor that once turned it into --max-tokens is gone.
    """
    defaults = (catalog_node or {}).get("defaults") or {}
    profile = agent_profile or {}
    model = defaults.get("model") or profile.get("model")
    provider_id = defaults.get("provider_id") or profile.get("provider_id")
    max_tokens = profile.get("max_tokens")
    if not model and not provider_id and max_tokens is None:
        return None
    binding = {"model": model, "provider_id": provider_id}
    if max_tokens is not None:
        binding["max_tokens"] = max_tokens
    return binding


def _skills(role_config: dict) -> dict | None:
    """Only the role-config fields, because they are the only live ones.

    Excluded deliberately, all three confirmed to have no runtime reader on
    either side of the wire: catalog `defaults.tools` and `.permissions` (never
    populated), `catalog_nodes.tool_assignments` (mapped into NodeConfig.Tools
    and never dereferenced by any C# code, zero hits in factory/), and
    `agent_scoring_profiles.allowed_mcp_servers` (deserialized into
    AgentRoleConfig and never read). Carrying a dead field into the registry
    would make it inherit the sprawl it exists to end.
    """
    skills = {
        "pi_tools": role_config.get("pi_tools"),
        "pi_extension": role_config.get("pi_extension"),
    }
    # `is not None`, not truthiness: `pi_tools: []` is "declared, and empty",
    # which must stay distinguishable from "role_config never mentioned it" —
    # the same rule the migration, model, repository and canonical_json all
    # already hold to. A truthy filter would silently demote the former into
    # the latter.
    return _declared_or_none(skills)


def _output_contract(role_config: dict) -> dict | None:
    contract = {
        "submit_tool": role_config.get("submit_tool"),
        "output_file": role_config.get("output_file"),
    }
    return _declared_or_none(contract)


def _declared_or_none(concept: dict) -> dict | None:
    """Drop only the sub-fields no source declared; keep the rest verbatim.

    The concept itself collapses to None only when every sub-field was
    undeclared (all None) — that is the one case meaning "no source ever
    mentioned this concept". If any sub-field survives, the concept WAS
    declared, even if what was declared is an empty list or "": returning
    {} instead of None here would re-introduce the exact ambiguity this
    helper exists to remove.
    """
    populated = {k: v for k, v in concept.items() if v is not None}
    return populated or None


def _execution_environment(role_config: dict) -> dict | None:
    """Amendment 3's sixth concept. unix_user is FACTORY_ISOLATION machinery and
    is not droppable."""
    env = {
        "unix_user": role_config.get("unix_user"),
        "readonly": role_config.get("readonly"),
        "max_retries": role_config.get("max_retries"),
    }
    return _declared_or_none(env)


def _provenance(role_name: str, catalog_node: dict | None, agent_profile: dict | None) -> dict:
    """Which representations this row was derived from.

    A missing source omits its key entirely rather than writing a fallback
    value — TestProvenance.test_derived_from_omits_sources_that_did_not_exist
    asserts this stays true.
    """
    sources = {"recipe": role_name, "role_config": role_name}
    if catalog_node:
        sources["catalog_node"] = catalog_node.get("name", role_name)
    if agent_profile:
        sources["agent_profile"] = agent_profile.get("role", role_name)
    return sources
