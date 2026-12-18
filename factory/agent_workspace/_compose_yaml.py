"""YAML scalar rendering for the generated compose file.

Prevents a quoting escape (F-25): hand-escaping only `"` let a backslash end a string early, and
compose interpolates `$VAR` inside values, so a secret containing `$` or a backslash arrived altered.
"""
from __future__ import annotations

_NAMED_ESCAPES = {'"': '\\"', "\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
# YAML reads these as line breaks inside a quoted scalar and would fold them away.
_YAML_LINE_BREAKS = {0x85, 0x2028, 0x2029}


def yaml_scalar(value: str) -> str:
    """A single-line double-quoted YAML scalar whose compose-interpolated value is `value`.

    Escapes are written for YAML, not borrowed from JSON: JSON spells a character above U+FFFF as a
    surrogate pair, which YAML reads back as two lone surrogates. `$` is doubled because compose
    reads `$$` as a literal `$`.
    """
    return '"' + "".join(_escape(ch) for ch in value.replace("$", "$$")) + '"'


def _escape(char: str) -> str:
    if char in _NAMED_ESCAPES:
        return _NAMED_ESCAPES[char]
    code = ord(char)
    if code > 0xFFFF:
        return f"\\U{code:08X}"
    if code < 0x20 or 0x7F <= code <= 0x9F or code in _YAML_LINE_BREAKS or 0xD800 <= code <= 0xDFFF:
        return f"\\u{code:04X}"
    return char
