"""Row-to-model mappers for asyncpg Record → domain objects.

Separated from repository classes so routers and tests can import
without pulling in asyncpg.
"""
import json as _json

from ..core.secret_view import present_engines, present_env, secret_refs_of
from ..models import AgentScoringProfile, Provider


_PLAIN_PROVIDER_COLUMNS = (
    "id", "display_name", "agent_provider", "base_url", "is_default", "is_active", "created_at", "updated_at",
)


def row_to_provider(row) -> Provider:
    """Every read path goes through here, so `present_env` is the one place a stored literal is withheld."""
    env = present_env("provider", row["id"], _decoded(row["env_vars"], {}))
    models = row["available_models"]
    return Provider(
        **{column: row[column] for column in _PLAIN_PROVIDER_COLUMNS},
        env_vars=env,
        secret_refs=secret_refs_of(env),
        available_models=(_json.loads(models) if isinstance(models, str) else list(models or [])),
        engines=present_engines(row["id"], _decoded(row["engines"], {})),
    )


def _decoded(value, default):
    return _json.loads(value) if isinstance(value, str) else dict(value or default)


def row_to_profile(row) -> AgentScoringProfile:
    trigger = row["trigger_config"]
    return AgentScoringProfile(
        role=row["role"],
        display_name=row["display_name"],
        description=row["description"],
        system_prompt=row.get("system_prompt", ""),
        timeout_seconds=row.get("timeout_seconds", 180),
        is_active=row.get("is_active", True),
        trigger_config=(_json.loads(trigger) if isinstance(trigger, str) else dict(trigger or {})),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
