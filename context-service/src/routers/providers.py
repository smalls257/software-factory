import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from ..config import Settings
from ..implementations.mappers import row_to_provider
from ..implementations.provider_auth_probe import HttpProviderAuthProbe
from ..interfaces import IProviderAuthProbe
from .secret_guard import engine_env_maps, reject_secret_literals
from ..provider_live_models import fetch_live_models, merge_live_model_ids
from ..provider_url_policy import provider_base_url_problem
from ..models import Provider, ProviderAuthStatus, UpsertProviderRequest
from ..models.provider_patch import PatchProviderRequest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/providers")


def get_provider_auth_probe(request: Request) -> IProviderAuthProbe:
    probe = getattr(request.app.state, "provider_auth_probe", None)
    if probe is None:
        probe = HttpProviderAuthProbe(bridge_token=_resolve_bridge_token(request), bridge_url=_resolve_bridge_url(request))
        request.app.state.provider_auth_probe = probe
    return probe


def _resolve_bridge_url(request: Request) -> str:
    app_settings = getattr(request.app.state, "settings", None)
    return getattr(app_settings, "host_cli_bridge_url", None) or Settings().host_cli_bridge_url


def _resolve_bridge_token(request: Request) -> str:
    app_settings = getattr(request.app.state, "settings", None)
    configured = getattr(app_settings, "host_cli_bridge_token", None)
    return configured or Settings().host_cli_bridge_token


@router.get("", response_model=list[Provider])
async def list_providers(request: Request):
    logger.info("list_providers: entry")
    repo = request.app.state.provider_repo
    rows = await repo.list_providers()
    return [row_to_provider(r) for r in rows]


@router.get("/{id}", response_model=Provider)
async def get_provider(id: str, request: Request):
    logger.info("get_provider: provider_id=%s", id)
    repo = request.app.state.provider_repo
    row = await repo.get_provider(id)
    if not row:
        logger.warning("get_provider: provider_id=%s not found", id)
        raise HTTPException(status_code=404, detail=f"Provider '{id}' not found")
    return row_to_provider(row)


@router.get("/{id}/auth-status", response_model=ProviderAuthStatus)
async def get_provider_auth_status(
    id: str,
    request: Request,
    probe: IProviderAuthProbe = Depends(get_provider_auth_probe),
) -> ProviderAuthStatus:
    logger.info("get_provider_auth_status: provider_id=%s", id)
    repo = request.app.state.provider_repo
    row = await repo.get_provider(id)
    if not row:
        logger.warning("get_provider_auth_status: provider_id=%s not found", id)
        raise HTTPException(status_code=404, detail=f"Provider '{id}' not found")
    return await probe.probe_auth_status(row_to_provider(row))


@router.put("/{id}", response_model=Provider)
async def upsert_provider(id: str, body: UpsertProviderRequest, request: Request):
    logger.info("upsert_provider: provider_id=%s", id)
    reject_secret_literals(body.env_vars, *engine_env_maps(body.engines))
    _require_acceptable_base_url(body.base_url)
    repo = request.app.state.provider_repo
    await repo.upsert_provider(id, body.model_dump())
    row = await repo.get_provider(id)
    return row_to_provider(row)


@router.patch("/{id}", response_model=Provider)
async def patch_provider(id: str, body: PatchProviderRequest, request: Request):
    """Merge fields into a provider; `env_vars` merges key by key and a null value deletes the key."""
    logger.info("patch_provider: provider_id=%s", id)
    reject_secret_literals(body.env_vars)
    _require_acceptable_base_url(body.base_url)
    row = await request.app.state.provider_repo.patch_provider(id, body.model_dump(exclude_unset=True))
    if row is None:
        raise HTTPException(status_code=404, detail=f"Provider '{id}' not found")
    return row_to_provider(row)


@router.delete("/{id}", status_code=204)
async def delete_provider(id: str, request: Request):
    logger.info("delete_provider: provider_id=%s", id)
    repo = request.app.state.provider_repo
    row = await repo.get_provider(id)
    if not row:
        logger.warning("delete_provider: provider_id=%s not found", id)
        raise HTTPException(status_code=404, detail=f"Provider '{id}' not found")
    if row["is_default"]:
        logger.warning("delete_provider: rejected default provider_id=%s", id)
        raise HTTPException(status_code=409, detail="Cannot delete the default provider")
    await repo.delete_provider(id)
    return JSONResponse(status_code=204, content=None)


def _require_acceptable_base_url(base_url: str | None) -> None:
    if problem := provider_base_url_problem(base_url):
        raise HTTPException(status_code=422, detail=problem)


@router.get("/{id}/models", response_model=list[str])
async def list_provider_models(id: str, request: Request):
    """Live query of models available from the provider's API."""
    logger.info("list_provider_models: provider_id=%s", id)
    repo = request.app.state.provider_repo
    row = await repo.get_provider(id)
    if not row:
        logger.warning("list_provider_models: provider_id=%s not found", id)
        raise HTTPException(status_code=404, detail=f"Provider '{id}' not found")
    provider = row_to_provider(row)
    return await fetch_live_models(provider, _resolve_bridge_token(request), _resolve_bridge_url(request))


@router.post("/{id}/models/refresh", response_model=Provider)
async def refresh_provider_models(id: str, request: Request):
    """Fetch live model ids and merge them onto the stored per-model entries."""
    logger.info("refresh_provider_models: provider_id=%s", id)
    repo = request.app.state.provider_repo
    row = await repo.get_provider(id)
    if not row:
        logger.warning("refresh_provider_models: provider_id=%s not found", id)
        raise HTTPException(status_code=404, detail=f"Provider '{id}' not found")
    provider = row_to_provider(row)
    live_ids = await fetch_live_models(provider, _resolve_bridge_token(request), _resolve_bridge_url(request))
    models = merge_live_model_ids(live_ids, provider.available_models)
    update = {
        "display_name": row["display_name"],
        "agent_provider": row["agent_provider"],
        "base_url": row["base_url"],
        "env_vars": provider.env_vars,
        "available_models": models,
        "is_default": row["is_default"],
        "is_active": row["is_active"],
    }
    await repo.upsert_provider(id, update)
    row = await repo.get_provider(id)
    return row_to_provider(row)
