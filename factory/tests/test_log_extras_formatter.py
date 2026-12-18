"""R002 moves values out of the log template into `extra={}`; a plain format
string drops them, so the worker's container log must render them."""

from __future__ import annotations

import logging
import sys

from factory.log_extras_formatter import ExtrasFormatter


def _record(extra: dict | None = None, exc_info=None) -> logging.LogRecord:
    logger = logging.getLogger("factory.test_extras")
    return logger.makeRecord(logger.name, logging.WARNING, __file__, 1,
                             "run loop failed", None, exc_info, extra=extra)


def test_extra_fields_are_appended_to_the_message_line():
    formatted = ExtrasFormatter("%(levelname)s %(name)s: %(message)s").format(
        _record({"cause": "RuntimeError: boom", "failures_in_window": 2}))

    assert formatted == ("WARNING factory.test_extras: run loop failed "
                         "cause='RuntimeError: boom' failures_in_window=2")


def test_a_record_without_extras_is_unchanged():
    fmt = "%(levelname)s: %(message)s"
    record = _record()
    assert ExtrasFormatter(fmt).format(record) == logging.Formatter(fmt).format(record)


def test_extras_stay_on_the_message_line_above_the_traceback():
    try:
        raise ValueError("boom")
    except ValueError:
        exc_info = sys.exc_info()

    formatted = ExtrasFormatter("%(message)s").format(_record({"attempt": 3}, exc_info))

    first_line, *rest = formatted.splitlines()
    assert first_line == "run loop failed attempt=3"
    assert rest[-1] == "ValueError: boom"
