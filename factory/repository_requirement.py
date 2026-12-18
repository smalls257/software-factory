"""Refuse a run with no repository when its loop has steps that work on one.

Violation prevented: Silent Fallback. A run without a repo URL gets an empty scratch
directory, so a loop such as build_feature used to start there: its agents wrote code into
a directory nobody would see, and its pull-request steps failed much later. The loop's own
nodes declare that they read `repo`, so the check needs no list of loop names.
"""

from __future__ import annotations

from factory.cycle_provider_env import NonRetryableCycleError


def require_repository(closure: dict) -> None:
    """Raise NonRetryableCycleError, naming the steps, when any node of the closure reads `repo`."""
    readers = nodes_reading_repo(closure)
    if readers:
        raise NonRetryableCycleError(
            f"this loop works on a repository ({', '.join(readers)} read it), but the run names none"
        )


def nodes_reading_repo(closure: dict) -> list[str]:
    """Names of the closure's nodes that declare `repo` among their reads, nested loops included."""
    readers: list[str] = []
    for node in closure.get("nodes") or []:
        if "repo" in ((node.get("config") or {}).get("reads") or []):
            readers.append(node.get("name") or "?")
        if isinstance(node.get("closure"), dict):
            readers.extend(nodes_reading_repo(node["closure"]))
    return readers
