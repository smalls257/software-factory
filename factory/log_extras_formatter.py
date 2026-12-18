"""Log formatter that renders a record's `extra={}` fields.

FACTORY-ROOT-R002 keeps values out of log templates and in `extra={}`, but a
plain `%(message)s` format string silently drops those fields, so the cause and
counts of a failure would vanish from the container log. This appends them as
`key=value` on the message line, above any traceback.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any

_STANDARD_RECORD_ATTRS = frozenset(
    vars(logging.LogRecord("", logging.INFO, "", 0, "", None, None))
) | {"message", "asctime"}


class ExtrasFormatter(logging.Formatter):
    def formatMessage(self, record: logging.LogRecord) -> str:
        extras = {key: value for key, value in vars(record).items()
                  if key not in _STANDARD_RECORD_ATTRS}
        rendered = super().formatMessage(record)
        if not extras:
            return rendered
        fields = " ".join(f"{key}={value!r}" for key, value in extras.items())
        return f"{rendered} {fields}"


class JsonLogFormatter(logging.Formatter):
    """Emit structured single-line JSON log records with extra fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_RECORD_ATTRS and key not in payload:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)
        return json.dumps(payload, default=str)


def build_text_formatter() -> logging.Formatter:
    """Return the human-readable text formatter that preserves extra={} fields."""
    return ExtrasFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
