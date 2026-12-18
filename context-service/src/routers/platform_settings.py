"""Platform-wide key/value settings.

Exposes the default loop template and runtime observability configuration.
Uses `app.state.platform_settings_repo` when wired at startup or constructs
`PlatformSettingsRepository(request.app.state.db_pool)` directly so callers
(and tests wiring only `app.state.db_pool`) work without extra startup setup.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..implementations.platform_settings_repository import (
    LangfuseTestResult,
    ObservabilitySettings,
    PlatformSettingsRepository,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/platform-settings", tags=["platform-settings"])


class DefaultLoopTemplate(BaseModel):
    name: str | None


class TestLangfuseRequest(BaseModel):
    base_url: str | None = None


def _get_repo(request: Request) -> PlatformSettingsRepository:
    repo = getattr(request.app.state, "platform_settings_repo", None)
    if repo is not None:
        return repo
    return PlatformSettingsRepository(request.app.state.db_pool)


@router.get("/default-loop-template", response_model=DefaultLoopTemplate)
async def get_default_loop_template(request: Request) -> DefaultLoopTemplate:
    logger.info("get_default_loop_template: entry")
    name = await _get_repo(request).get_default_loop_template()
    return DefaultLoopTemplate(name=name)


@router.put("/default-loop-template", response_model=DefaultLoopTemplate)
async def set_default_loop_template(
    body: DefaultLoopTemplate,
    request: Request,
) -> DefaultLoopTemplate:
    logger.info("set_default_loop_template: name=%s", body.name)
    if body.name is not None:
        await _require_published_loop(request, body.name)
    await _get_repo(request).set_default_loop_template(body.name)
    return body


@router.get("/observability", response_model=ObservabilitySettings)
async def get_observability_settings(request: Request) -> ObservabilitySettings:
    logger.info("get_observability_settings: entry")
    return await _get_repo(request).get_observability()


@router.put("/observability", response_model=ObservabilitySettings)
async def set_observability_settings(
    body: ObservabilitySettings,
    request: Request,
) -> ObservabilitySettings:
    logger.info(
        "set_observability_settings: log_level=%s log_format=%s langfuse_enabled=%s",
        body.log_level,
        body.log_format,
        body.langfuse_enabled,
    )
    return await _get_repo(request).set_observability(body)


@router.post("/observability/test-langfuse", response_model=LangfuseTestResult)
async def test_langfuse_connection(
    request: Request,
    body: TestLangfuseRequest | None = None,
) -> LangfuseTestResult:
    base_url = body.base_url if body is not None else None
    logger.info("test_langfuse_connection: base_url=%s", base_url or "<stored>")
    return await _get_repo(request).test_langfuse(base_url=base_url)


async def _require_published_loop(request: Request, name: str) -> None:
    loop_version = await request.app.state.loop_repo.get_loop_version(name)
    if loop_version is not None:
        return
    logger.warning("set_default_loop_template: loop '%s' not found", name)
    raise HTTPException(422, {"errors": [f"loop '{name}' not found"]})
