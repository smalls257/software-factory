"""Wall-clock timing for a node phase.

Prevents a Black Box: every slow phase leaves a start and elapsed line in the perf log.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager

_perf_logger = logging.getLogger("factory.perf")




@contextmanager
def timed(label: str):
    """Log elapsed wall-clock time for a phase.

    Usage:
        with timed("coder agent"):
            ...
    Logs: ⏱ coder agent: 142.3s
    """
    start = time.monotonic()
    _perf_logger.info("▶ %s started", label)
    try:
        yield
    finally:
        elapsed = time.monotonic() - start
        _perf_logger.info("⏱ %s: %.1fs", label, elapsed)
