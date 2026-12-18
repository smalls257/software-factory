"""Remove leftover factory-* temp dirs older than N hours."""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

logger = logging.getLogger(__name__)


def prune_tmpdirs(roots: list[str], hours: int, prefix: str = "factory-") -> int:
    """Walk each root, remove matching dirs older than `hours`. Returns count removed."""
    cutoff = time.time() - (hours * 3600)
    return sum(_prune_root(Path(r), cutoff, prefix) for r in roots)


def _prune_root(root: Path, cutoff: float, prefix: str) -> int:
    if not root.is_dir():
        return 0
    return sum(_try_remove_old(entry, cutoff) for entry in root.iterdir() if entry.name.startswith(prefix))


def _try_remove_old(entry: Path, cutoff: float) -> int:
    try:
        mtime = entry.stat().st_mtime
    except FileNotFoundError:
        return 0
    if mtime >= cutoff:
        return 0
    return _safe_rmtree(entry)


def _safe_rmtree(entry: Path) -> int:
    try:
        shutil.rmtree(entry)
    except Exception:
        # A single stuck dir (e.g. permission) must not abort the whole sweep.
        logger.warning("retention.tmpdir: failed to remove %s", entry, exc_info=True)
        return 0
    logger.info("retention.tmpdir: removed %s", entry)
    return 1
