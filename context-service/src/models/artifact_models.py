"""Pydantic models for Git-backed artifact sources, skills, prompts, and plugins."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

SourceKind = Literal["git_repo", "external_plugin"]
AuthMode = Literal["none", "github_read"]
PluginKind = Literal["git_bundle", "external"]


class ArtifactSource(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    namespace: str = "local"
    name: str
    kind: SourceKind = "git_repo"
    repo_url: str
    branch: str = "main"
    path_prefix: str = ""
    auth_mode: AuthMode = "none"
    auth_secret_ref: str | None = None
    enabled: bool = True
    last_synced_at: datetime | None = None
    last_commit_sha: str | None = None
    last_sync_status: str | None = None
    last_sync_error: str | None = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class _NoFreeFormSecretName(BaseModel):
    """auth_secret_ref let a caller pick any env var of this service to be sent as a git token."""

    @field_validator("auth_secret_ref", check_fields=False)
    @classmethod
    def _refuse(cls, value: str | None) -> str | None:
        if value is not None:
            raise ValueError("auth_secret_ref is removed; use auth_mode='github_read' (the service's own REGISTRY_GITHUB_TOKEN)")
        return value


class CreateArtifactSourceRequest(_NoFreeFormSecretName):
    namespace: str = "local"
    name: str
    kind: SourceKind = "git_repo"
    repo_url: str
    branch: str = "main"
    path_prefix: str = ""
    auth_mode: AuthMode = "none"
    auth_secret_ref: str | None = None
    enabled: bool = True


class UpdateArtifactSourceRequest(_NoFreeFormSecretName):
    kind: SourceKind | None = None
    repo_url: str | None = None
    branch: str | None = None
    path_prefix: str | None = None
    auth_mode: AuthMode | None = None
    auth_secret_ref: str | None = None
    enabled: bool | None = None


class SyncOutcome(BaseModel):
    source: str
    status: Literal["ok", "error"]
    commit_sha: str | None = None
    skills_synced: int = 0
    prompts_synced: int = 0
    plugins_synced: int = 0
    mcp_servers_synced: int = 0
    loops_synced: int = 0
    # Named so a resync never changes the registry without saying so; entries read "<kind>:<name>".
    deactivated: list[str] = Field(default_factory=list)
    refused: list[str] = Field(default_factory=list)
    changed: list[str] = Field(default_factory=list)
    error: str | None = None


class Skill(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    namespace: str = "local"
    name: str
    version: int = 1
    description: str = ""
    instructions: str = ""
    tools: list[Any] = Field(default_factory=list)
    # C7: the whole skill directory as [{"path": "relative/posix", "content": "text"}].
    files: list[dict[str, str]] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    source_id: str | None = None
    source_path: str | None = None
    source_commit_sha: str | None = None
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class CreateSkillRequest(BaseModel):
    namespace: str = "local"
    name: str
    version: int = 1
    description: str = ""
    instructions: str = ""
    tools: list[Any] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    is_active: bool = True


class UpdateSkillRequest(BaseModel):
    description: str | None = None
    instructions: str | None = None
    tools: list[Any] | None = None
    tags: list[str] | None = None
    is_active: bool | None = None


class Prompt(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    namespace: str = "local"
    name: str
    version: int = 1
    description: str = ""
    template: str = ""
    parameters: list[Any] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    source_id: str | None = None
    source_path: str | None = None
    source_commit_sha: str | None = None
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class CreatePromptRequest(BaseModel):
    namespace: str = "local"
    name: str
    version: int = 1
    description: str = ""
    template: str = ""
    parameters: list[Any] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    is_active: bool = True


class UpdatePromptRequest(BaseModel):
    description: str | None = None
    template: str | None = None
    parameters: list[Any] | None = None
    tags: list[str] | None = None
    is_active: bool | None = None


class Plugin(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    namespace: str = "local"
    name: str
    version: str = "1.0.0"
    kind: PluginKind = "git_bundle"
    description: str = ""
    manifest: dict[str, Any] = Field(default_factory=dict)
    files: list[dict[str, str]] = Field(default_factory=list)
    source_url: str | None = None
    source_id: str | None = None
    source_path: str | None = None
    source_commit_sha: str | None = None
    enabled: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class CreatePluginRequest(BaseModel):
    namespace: str = "local"
    name: str
    version: str = "1.0.0"
    kind: PluginKind = "git_bundle"
    description: str = ""
    manifest: dict[str, Any] = Field(default_factory=dict)
    source_url: str | None = None
    enabled: bool = True


class UpdatePluginRequest(BaseModel):
    version: str | None = None
    kind: PluginKind | None = None
    description: str | None = None
    manifest: dict[str, Any] | None = None
    source_url: str | None = None
    enabled: bool | None = None
