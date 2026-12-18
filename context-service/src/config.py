import re

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    qdrant_url: str = "http://qdrant:6333"
    qdrant_collection: str = "memories"
    embedding_dim: int = 4096  # Qwen3-Embedding-8B-Q8_0 output dimension

    falkordb_url: str = "redis://falkordb:6379"

    postgres_url: str = "postgresql://postgres:postgres@postgres:5432/factory_orchestrator"

    llama_cpp_url: str = "http://localhost:8089"
    llama_cpp_embed_model: str = "Qwen3-Embedding-8B-Q8_0"
    llama_cpp_chat_model: str = "Qwen3-Coder-Next-UD-Q4_K_XL"

    default_search_k: int = 20       # candidates retrieved from Qdrant before scoring
    extraction_max_memories: int = 10  # max memories extracted per run

    # Service-to-service auth key (X-Api-Key). Mirror of the orchestrator's
    # OrchestratorApiKey. None => the gate fails closed (503) for authed routes.
    context_service_api_key: str | None = None

    # Caller identity (see security/caller_identity.py). Comma- or semicolon-separated so compose can set them as env vars.
    operator_networks: str = Field(
        default="127.0.0.0/8,::1/128", validation_alias="FACTORY_OPERATOR_NETWORKS"
    )
    allowed_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000", validation_alias="FACTORY_ALLOWED_ORIGINS"
    )
    # Host-header allowlist: a DNS-rebinding page arrives with its own hostname and is refused.
    allowed_hosts: str = Field(
        default="localhost,127.0.0.1", validation_alias="FACTORY_ALLOWED_HOSTS"
    )

    host_cli_bridge_token: str = ""
    # The only origin the bridge token is ever sent to; a provider repointed elsewhere gets no token.
    host_cli_bridge_url: str = "http://host.docker.internal:8099"

    # Which stack this process belongs to. Browser tests refuse to run unless it
    # is "e2e", so a missing variable must read as the live stack, never as e2e.
    stack_role: str = Field(default="live", validation_alias="FACTORY_STACK_ROLE")

    # extra="ignore": dev shells export many env vars (host_home, github_owner, …)
    # unrelated to this service. Pydantic Settings v2 defaults to forbidding them,
    # which crashes the test suite on developer machines.
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


    def operator_network_list(self) -> tuple[str, ...]:
        return _split(self.operator_networks)

    def allowed_origin_list(self) -> tuple[str, ...]:
        return _split(self.allowed_origins)

    def allowed_host_list(self) -> list[str]:
        return list(_split(self.allowed_hosts))


def _split(comma_separated: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in re.split(r"[,;]", comma_separated) if part.strip())


settings = Settings()
