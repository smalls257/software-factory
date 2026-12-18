"""GET /secret-requirements: the worker secret names the active registry needs.

Names only; there is no value anywhere in the control plane to return. Studio
joins this list with each worker's readiness to show what is present or missing.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ..core.secret_requirements import registry_secret_requirements
from ..implementations.mappers import row_to_provider

router = APIRouter(prefix="/secret-requirements", tags=["secrets"])


@router.get("", response_model=list[dict])
async def list_secret_requirements(request: Request, namespace: str = "local"):
    state = request.app.state
    providers = [p for p in await state.provider_repo.list_providers() if p["is_active"]]
    servers = [s.model_dump() for s in await state.mcp_server_repo.list_all(is_active=True)]
    nodes = [n.model_dump() for n in await state.catalog_repo.list_all()]
    return registry_secret_requirements(
        providers=[_decoded_provider(p) for p in providers], mcp_servers=servers,
        agents=_latest_active_agents(await state.agent_definition_repo.list_agent_definitions(namespace)),
        loops=await _latest_loop_versions(state.loop_repo, namespace), catalog_nodes=nodes,
    )


def _decoded_provider(row) -> dict:
    provider = row_to_provider(row)
    return {"id": provider.id, "env_vars": provider.env_vars, "engines": provider.engines}


def _latest_active_agents(definitions: list[dict]) -> list[dict]:
    latest: dict[str, dict] = {}
    for definition in definitions:
        if definition.get("is_active", True) and definition["name"] not in latest:
            latest[definition["name"]] = definition
    return list(latest.values())


async def _latest_loop_versions(loop_repo, namespace: str) -> list[dict]:
    loops = await loop_repo.list_loops(namespace)
    versions = [await loop_repo.get_loop_version(loop["name"], namespace, loop["latest_version"]) for loop in loops if loop.get("latest_version")]
    return [v for v in versions if v]
