"""Text-reply path of a role run: retry wording and JSON recovery from prose.

Prevents a Leaky Narrative: the engine asks for a parsed, validated reply and a
correction message; how JSON is dug out of model text stays behind this seam.
"""

from __future__ import annotations

import json
import re
from typing import Type, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


def _params_for_attempt(params: dict, attempt: int, last_error: str, role_cfg: dict) -> dict:
    if attempt == 0:
        return params
    tool_name = role_cfg.get("submit_tool")
    return {**params, "retry_message": _retry_message(last_error, tool_name=tool_name)}


def _retry_message(validation_error: str, *, tool_name: str | None = None) -> str:
    """Build the correction the model sees on retry.

    A tool-calling role (coder, reviewer, test_writer) never emits JSON text —
    it calls a registered tool. Telling it to "emit valid JSON, no markdown
    fences" is guidance for a mechanism it doesn't use, which makes the retry
    *less* likely to succeed than the first attempt. `tool_name` selects the
    correction that matches how this role actually produces output.
    """
    if tool_name:
        return (
            f"Your previous output was invalid: {validation_error}. "
            f"Call the {tool_name} tool again with corrected, complete arguments "
            "for every required field — do not respond with prose."
        )
    return (
        f"Your previous output was invalid: {validation_error}. "
        "Emit valid JSON matching the schema exactly — no prose, no markdown fences."
    )


def _parse_and_validate(text: str, schema: Type[T]) -> tuple[T | None, str]:
    """Extract and validate JSON from assistant text. Returns (result, error_msg)."""
    raw = _extract_json(text)
    if raw is None:
        return None, f"no JSON found in output: {text[:200]!r}"
    try:
        return schema.model_validate(raw), ""
    except ValidationError as exc:
        return None, str(exc)


def _extract_json(text: str) -> dict | list | None:
    """Return the last parseable JSON object or array in text.

    Models sometimes emit reasoning prose before the JSON — scanning from the
    rightmost opening brace finds the last (most complete) block.
    """
    stripped = text.strip()
    # Fast path: the entire output is JSON.
    try:
        data = json.loads(stripped)
        if isinstance(data, (dict, list)):
            return data
    except json.JSONDecodeError:
        pass
    # Scan backward from the last opening delimiter.
    for start_char in ('{', '['):
        last = stripped.rfind(start_char)
        if last == -1:
            continue
        try:
            data = json.loads(stripped[last:])
            if isinstance(data, (dict, list)):
                return data
        except json.JSONDecodeError:
            pass
    # Last resort: greedy DOTALL match.
    for pattern in (r'\{.*\}', r'\[.*\]'):
        m = re.search(pattern, stripped, re.DOTALL)
        if m:
            try:
                data = json.loads(m.group())
                if isinstance(data, (dict, list)):
                    return data
            except json.JSONDecodeError:
                pass
    return None
