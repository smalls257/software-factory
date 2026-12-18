"""What must exist before the merge node may call GitHub."""
from __future__ import annotations

from factory.state import FactoryState


def merge_refusal_reason(state: FactoryState) -> str | None:
    if not state.get("pr_number"):
        return "there is no pull request to merge"
    if not state.get("pr_scored_head_sha"):
        return "no scored head commit to pin the merge to, so an unreviewed push could ride in"
    return None
