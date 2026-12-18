"""Publishing skills and prompts, whose tables hold one row per name.

`upsert_from_source` overwrites that row and forces `is_active = TRUE`, so an
unconditional upsert at boot would undo an operator's edit or switch-off. The
kit may only fill a gap or move a row forward to a higher version."""

from __future__ import annotations


async def publish_named_item(repo, item) -> bool:
    """Publish when no row exists, or the stored row is active and older. Returns whether it wrote."""
    stored = await repo.get_by_name(item.name, item.namespace)
    if stored is not None and not _kit_may_replace(stored, item):
        return False
    await repo.upsert_from_source(item)
    return True


def _kit_may_replace(stored, item) -> bool:
    # An inactive row was switched off on purpose; a version at or above the kit's is newer or equal work.
    return stored.is_active and stored.version < item.version
