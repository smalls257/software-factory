"""Which stored env and header keys may hold a plain value; every other key must hold a `secret://` ref.

Violation prevented: Leaky Narrative. A credential-name heuristic (secret_literal_problem) misses names
nobody listed, so the stored shape is made structural: a value is a ref, a keyless placeholder, empty,
or sits on a key whose job is known to be non-secret. Provider and MCP records are copied into every pin.
PI_ keys are listed one by one: a wildcard would make any unlisted PI_ name a place to park a raw secret.
"""
from __future__ import annotations

import re

from .secret_refs import KEYLESS_PLACEHOLDERS, is_plain_flag, parse_secret_ref

_NON_SECRET_KEY = re.compile(
    r"^(pi_(provider|model|base_url|context_window|timeout_seconds|max_turns|max_tokens|toolchain|version|offline"
    r"|turn_budget_seconds|stdin_close_grace_seconds|supports_usage_in_streaming)"
    r"|(openai_)?(base_url|host)|[a-z0-9_]*_(base_url|host|model|model_id|provider|context_window|region)"
    r"|(factory_)?auth_mode|log_level|accept|content_type|user_agent)$"
)


def unlisted_literal_problem(key: str, value: object) -> str | None:
    """Why a plain value may not sit on `key`, naming the key only. None for refs, placeholders and listed keys."""
    if not isinstance(value, str) or not value or value in KEYLESS_PLACEHOLDERS:
        return None
    if is_plain_flag(value) or _is_ref(value) or _NON_SECRET_KEY.match(key.lower().replace("-", "_")):
        return None
    return f"{key} holds a plain value; only secret://<name> references or known non-secret keys may be stored"


def _is_ref(value: str) -> bool:
    try:
        return parse_secret_ref(value) is not None
    except ValueError:
        return False
