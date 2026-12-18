from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ProviderAuthStatus(BaseModel):
    """Live authentication and reachability probe snapshot for a registered provider."""

    model_config = ConfigDict(frozen=True)

    provider_id: str
    auth_mode: str
    bridge_reachable: bool = False
    cli_installed: bool = False
    version: str | None = None
    codespaces_sso_ready: bool = False
    has_base_url: bool = False
    has_credentials: bool = False
