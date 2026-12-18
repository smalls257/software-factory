from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ..implementations.mappers import row_to_profile, row_to_provider
from ..models import AgentScoringProfile, RoleModelBinding, UpsertAgentProfileRequest

router = APIRouter(prefix="/agents")


@router.get("", response_model=list[AgentScoringProfile])
async def list_agents(request: Request):
    repo = request.app.state.agent_profile_repo
    rows = await repo.list_agent_profiles()
    return [row_to_profile(r) for r in rows]


@router.get("/{role}", response_model=AgentScoringProfile)
async def get_agent(role: str, request: Request):
    repo = request.app.state.agent_profile_repo
    row = await repo.get_agent_profile(role)
    if not row:
        raise HTTPException(status_code=404, detail=f"Agent profile '{role}' not found")
    return row_to_profile(row)


@router.get("/{role}/model-binding", response_model=RoleModelBinding)
async def get_role_model_binding(role: str, request: Request):
    """Separate from the profile: the worker prefers a profile's provider over the agent definition's own."""
    row = await request.app.state.agent_profile_repo.get_agent_profile(role)
    if not row:
        raise HTTPException(status_code=404, detail=f"Agent profile '{role}' not found")
    provider_id = row.get("provider_id")
    if not provider_id:
        return RoleModelBinding(role=role, model=row.get("model"))
    provider = await request.app.state.provider_repo.get_provider(provider_id)
    if not provider:
        raise HTTPException(status_code=409, detail=f"Role '{role}' is bound to provider '{provider_id}', which does not exist")
    return RoleModelBinding(role=role, model=row.get("model"), provider=row_to_provider(provider))


@router.put("/{role}", response_model=AgentScoringProfile)
async def upsert_agent(role: str, body: UpsertAgentProfileRequest, request: Request):
    repo = request.app.state.agent_profile_repo
    await repo.upsert_agent_profile(role, body.model_dump())
    row = await repo.get_agent_profile(role)
    return row_to_profile(row)


@router.delete("/{role}", status_code=204)
async def delete_agent(role: str, request: Request):
    repo = request.app.state.agent_profile_repo
    row = await repo.get_agent_profile(role)
    if not row:
        raise HTTPException(status_code=404, detail=f"Agent profile '{role}' not found")
    await repo.delete_agent_profile(role)
    return JSONResponse(status_code=204, content=None)
