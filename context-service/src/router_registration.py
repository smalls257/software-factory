"""Every HTTP router the service exposes, in one place, so main.py stays the wiring of the app itself."""
from __future__ import annotations

from fastapi import FastAPI

from .routers import agent_definitions, agents, context, extract, health, memories, providers
from .routers import secret_requirements as secret_requirements_router
from .routers import artifact_sources as artifact_sources_router
from .routers import catalog as catalog_router
from .routers import plugins as plugins_router
from .routers import prompts as prompts_router
from .routers import skills as skills_router
from .routers import state_fields as state_fields_router
from .routers import tools as tools_router
from .routers import mcp_servers as mcp_servers_router
from .routers import platform_settings as platform_settings_router
from .routers import loops as loops_router
from .routers import pins as pins_router


_ROUTERS = (
    health.router,
    context.router,
    extract.router,
    memories.router,
    agents.router,
    agent_definitions.router,
    providers.router,
    secret_requirements_router.router,
    catalog_router.router,
    state_fields_router.router,
    tools_router.router,
    mcp_servers_router.router,
    platform_settings_router.router,
    loops_router.router,
    pins_router.router,
    artifact_sources_router.router,
    skills_router.router,
    prompts_router.router,
    plugins_router.router,
)


def register_routers(app: FastAPI) -> None:
    for module_router in _ROUTERS:
        app.include_router(module_router)
