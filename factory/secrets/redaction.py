"""Logging filter that replaces known secret values with ***REDACTED***.

Used as defense-in-depth — plaintext shouldn't ever reach a logger in the
first place. If it does, this shim catches it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass


@dataclass
class _RedactionFilter(logging.Filter):
    secret_values: tuple[str, ...]

    def filter(self, record: logging.LogRecord) -> bool:
        if not self.secret_values:
            return True
        msg = record.getMessage()
        changed = msg
        for v in self.secret_values:
            if v and v in changed:
                changed = changed.replace(v, "***REDACTED***")
        if changed is not msg:
            record.msg = changed
            record.args = ()
        return True


def install_redaction_filter(logger: logging.Logger, *, secret_values: list[str]) -> None:
    logger.addFilter(_RedactionFilter(secret_values=tuple(secret_values)))
