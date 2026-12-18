"""Seed the agents registry from the three representations it absorbs.

I/O only — the derivation itself is pure and lives in
factory/composition/agent_derivation.py.

Exit code is load-bearing: a role that was asked for and did not land exits
non-zero. Tracker #117's blueprint seeder printed `skipped` on a conflict and
exited 0, so a graph change could never reach production while looking like it
had; this seeder must not repeat that.
"""
import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import yaml

from factory._context_service_auth import context_service_auth_headers
from factory.composition.agent_derivation import derive_agent_definition
from factory.config import context_service_url
from factory.role_runner import _load_role_config

logger = logging.getLogger(__name__)

# The starter kit publishes the coder, the test writer and the reviewers; their role and recipe
# files are gone, so seeding them here would read files that no longer exist.
PIPELINE_ROLES = ["pull_request_risk_scorer"]

# The two fields resolve_model_binding actually arbitrates between the two
# writable homes (factory/nodes/_shared.py). Not every field either source
# carries — max_tokens, for instance, is profile-only and has no catalog
# counterpart to disagree with.
_ARBITRATED_MODEL_BINDING_FIELDS = ("model", "provider_id")

_RECIPES = Path(__file__).parents[1] / "recipes"


@dataclass
class SeedResult:
    written: list[str] = field(default_factory=list)
    failures: dict[str, str] = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        return 1 if self.failures else 0


async def seed_agent_definitions(
    repo, roles: list[str] | None = None, base_url: str | None = None
) -> SeedResult:
    """base_url defaults to context_service_url() — the same host
    agent_env_overrides resolves against — so a role's fetched sources and its
    written row always describe the same registry."""
    result = SeedResult()
    resolved_base_url = (base_url or context_service_url()).rstrip("/")
    async with httpx.AsyncClient() as client:
        for role in roles or PIPELINE_ROLES:
            await _seed_role(repo, role, client, resolved_base_url, result)
    return result


async def _seed_role(
    repo, role: str, client: httpx.AsyncClient, base_url: str, result: SeedResult
) -> None:
    """Two try blocks, not one: a bad recipe file, malformed YAML, or an
    unreachable context-service is this role's data being wrong and belongs
    in `failures`. An AttributeError or KeyError out of _definition_for is
    this code being wrong — it must abort the run instead of being filed
    next to a data problem, which is what one shared `except Exception` did.
    The write's exception type is whatever the injected repo raises, which
    the repo contract leaves unconstrained, so it stays caught broadly —
    same as seed_blueprints.py's write already does.
    """
    try:
        definition = await _definition_for(role, client, base_url)
    except (OSError, yaml.YAMLError, httpx.HTTPError) as exc:
        _record_failure(result, role, exc)
        return
    try:
        await repo.upsert_agent_definition(definition)
    except Exception as exc:
        _record_failure(result, role, exc)
        return
    result.written.append(role)
    print(f"wrote agent definition: {role}")


def _record_failure(result: SeedResult, role: str, exc: Exception) -> None:
    result.failures[role] = str(exc)
    print(f"FAILED agent definition: {role}: {exc}", file=sys.stderr)


async def _definition_for(role: str, client: httpx.AsyncClient, base_url: str) -> dict:
    role_config = _load_role_config(role)
    # role_config["recipe"] already carries the .yaml suffix (see
    # factory/roles/pull_request_risk_scorer.yaml: "recipe: pull_request_risk_scorer.yaml") and is joined directly
    # against the recipes dir by _render_recipe in
    # factory/agents/backends/pi.py — appending ".yaml" again here would look
    # up "coder.yaml.yaml" and raise FileNotFoundError for every role.
    recipe_filename = role_config.get("recipe", f"{role}.yaml")
    recipe = yaml.safe_load((_RECIPES / recipe_filename).read_text())
    catalog_node = await _fetch_source(client, f"{base_url}/api/catalog/nodes/{_catalog_node_name(role)}")
    agent_profile = await _fetch_source(client, f"{base_url}/agents/{role}")
    _log_model_binding_divergence(role, catalog_node, agent_profile)
    return derive_agent_definition(role, recipe, role_config, catalog_node, agent_profile)


def _log_model_binding_divergence(
    role: str, catalog_node: dict | None, agent_profile: dict | None
) -> None:
    """Visibility only — the catalog already wins in derive_agent_definition's
    _model_binding, and that precedence is not in question here. What is
    missing is any signal that a profile edit had no effect, which is how the
    live reviewer/gemma-vs-qwen drift went unnoticed. Not a failure: the
    written value is still correct, so this never touches result.failures or
    the exit code."""
    defaults = (catalog_node or {}).get("defaults") or {}
    profile = agent_profile or {}
    for source_field in _ARBITRATED_MODEL_BINDING_FIELDS:
        catalog_value = defaults.get(source_field)
        profile_value = profile.get(source_field)
        # Absence is not disagreement: a source that declared nothing for
        # this field is not part of a conflict, it is simply not a source.
        if catalog_value is None or profile_value is None:
            continue
        if catalog_value == profile_value:
            continue
        logger.warning(
            "agent_definition_divergence role=%s field=%s catalog_value=%r "
            "profile_value=%r winner=catalog (catalog_nodes.defaults wins over "
            "agent_scoring_profiles in resolve_model_binding — the profile "
            "value has no effect)",
            role,
            source_field,
            catalog_value,
            profile_value,
        )


_CATALOG_NODE_NAMES: dict[str, str] = {
    # Verified by hand against context-service/src/seed_catalog.py. The role keeps the name of
    # its role file and its agent row, while the action that runs it is score_pull_request_risk.
    "pull_request_risk_scorer": "score_pull_request_risk",
}


def _catalog_node_name(role: str) -> str:
    """Map a role name to its catalog node id via an explicit table, not a
    blanket `.replace("-", "_")`.

    The blanket transform happened to be right for today's one divergence
    and would be silently wrong for a future role whose catalog name
    diverges some other way: the wrong guess 404s, and _fetch_source already
    treats a 404 as "this role legitimately has no catalog node" — so the
    bug would be invisible, exactly the defect the final review caught once
    in this file. A role missing from this table raises immediately instead
    of guessing.

    This still cannot catch a *typo inside* a registered entry (e.g. mapping
    pull_request_risk_scorer to a name that itself does not exist) — that would still
    404 and read as "no catalog row." Closing that gap would need the
    seeder to know, independently of this table, which roles are expected
    to have a row at all; it does not have that information today, so this
    function does not claim to solve it.
    """
    if role not in _CATALOG_NODE_NAMES:
        raise KeyError(
            f"role {role!r} has no registered catalog node name — add one "
            "to _CATALOG_NODE_NAMES in factory/scripts/seed_agent_definitions.py"
        )
    return _CATALOG_NODE_NAMES[role]


async def _fetch_source(client: httpx.AsyncClient, url: str) -> dict | None:
    """One optional upstream source for derivation.

    A 404 means the source genuinely declared nothing for this role — a
    legitimate outcome derive_agent_definition already handles by omitting it
    from `derived_from`. Any other non-2xx must fail the role exactly like a
    failed write would; swallowing it here would make a context-service
    outage look identical to an absent row.
    """
    response = await client.get(url, headers=context_service_auth_headers(), timeout=10.0)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


class HttpAgentDefinitionWriter:
    """Writes definitions to context-service over HTTP.

    The seeder depends on this one method, not on httpx — which is why its
    logic stays testable with no network and why the recording fake in the
    tests is a faithful stand-in rather than a mock of a transport.
    """

    def __init__(self, base_url: str):
        self._base_url = base_url.rstrip("/")

    async def upsert_agent_definition(self, definition: dict) -> None:
        import httpx

        from factory._context_service_auth import context_service_auth_headers

        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self._base_url}/agent-definitions",
                json=definition,
                headers=context_service_auth_headers(),
                timeout=30.0,
            )
        response.raise_for_status()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed agent definitions")
    parser.add_argument("--base-url", default="http://localhost:8090")
    args = parser.parse_args()
    writer = HttpAgentDefinitionWriter(args.base_url)
    result = asyncio.run(seed_agent_definitions(writer, base_url=args.base_url))
    sys.exit(result.exit_code)


if __name__ == "__main__":
    main()
