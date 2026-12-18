"""Delete Langfuse traces + dependent observations older than the retention
window. Operates directly against the Langfuse Postgres DB because Langfuse
does not expose a public age-based bulk-delete endpoint."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


def prune_langfuse_traces(connection, days: int, now: datetime | None = None) -> int:
    """Delete traces + observations older than `days`. Returns total rows deleted."""
    fallback_now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff_iso = ((now or fallback_now) - timedelta(days=days)).isoformat()
    deleted = _delete_older_than(connection, "observations", cutoff_iso)
    deleted += _delete_older_than(connection, "traces", cutoff_iso)
    connection.commit()
    logger.info("retention.langfuse: deleted %d rows (older than %s)", deleted, cutoff_iso)
    return deleted


def _delete_older_than(connection, table: str, cutoff_iso: str) -> int:
    # observations deleted before traces so a FK-enforcing DB never rejects the delete.
    cur = connection.execute(f"DELETE FROM {table} WHERE created_at < ?", (cutoff_iso,))
    return max(getattr(cur, "rowcount", 0) or 0, 0)
