"""Does the branch carry work beyond its base? Answers from history, not from this round's working tree.

Violation prevented: Leaky Narrative / Silent Fallback. "The tree is clean" and "the branch has no
work" are different facts. Treating them as one failed runs whose earlier rounds had already
committed real work, and it made a run with no work at all look the same as a run with some.
"""

from __future__ import annotations

from collections.abc import Callable
from subprocess import CompletedProcess

from factory.result import Err, Ok, Result

GitRunner = Callable[..., CompletedProcess[str]]

# The remote-tracking ref, because the clone's local "main" can lag or be absent in a fresh sandbox.
BASE_REF = "origin/main"


def count_commits_ahead(git: GitRunner, base_ref: str = BASE_REF) -> Result[int]:
    """Commits reachable from HEAD but not from the base. Err when git cannot say."""
    counted = git("rev-list", "--count", f"{base_ref}..HEAD")
    said = counted.stdout.strip()
    if counted.returncode != 0 or not said.isdigit():
        return Err(f"cannot count commits ahead of {base_ref}: {(counted.stderr or said).strip()[:300]}")
    return Ok(int(said))
