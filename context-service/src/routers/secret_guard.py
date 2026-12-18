"""Write-side refusal of secret literals, as an HTTP 422 that never repeats the value.

Violation prevented: Leaky Narrative. A pydantic validator would put the rejected
input into FastAPI's 422 body, echoing the secret back to the caller and into
access logs. Refusing here names the key and nothing else.
"""
from __future__ import annotations

from fastapi import HTTPException

from ..core.secret_view import env_literal_problem


def reject_secret_literals(*env_maps: object) -> None:
    """Raise 422 naming the first key whose value is a literal secret instead of a `secret://` reference."""
    for env_map in env_maps:
        if problem := env_literal_problem(env_map):
            raise HTTPException(status_code=422, detail=problem)


def engine_env_maps(engines: dict | None) -> list[object]:
    return [block.get("env_vars") for block in (engines or {}).values() if isinstance(block, dict)]
