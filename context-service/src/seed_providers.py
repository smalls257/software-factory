"""Idempotent startup seed for built-in providers.

WHY EMPTY (Anchor): a built-in provider row names a vendor, and vendor identity
lives only in registry data. The built-in CLI provider therefore ships in migration
058, which is where a vendor literal is allowed. This mechanism stays so a future
built-in can be added as data without rebuilding the seeding path.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

BUILT_IN_PROVIDER_SEEDS: dict[str, dict[str, Any]] = {}


async def seed_providers(provider_repo: Any) -> bool:
    """Insert every built-in provider that is missing; True when any row was inserted."""
    seeded = [await _seed_one(provider_repo, id, data) for id, data in BUILT_IN_PROVIDER_SEEDS.items()]
    return any(seeded)


async def _seed_one(provider_repo: Any, provider_id: str, data: dict[str, Any]) -> bool:
    inserted = bool(await provider_repo.seed_provider(provider_id, data))
    verb = "Seeded" if inserted else "Left as configured"
    logger.info("%s built-in provider: %s", verb, provider_id)
    return inserted
