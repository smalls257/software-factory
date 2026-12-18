"""The `secret://<name>` reference grammar.

Violation prevented: Leaky Narrative. Loops, providers and pins carry only the
NAME of a secret; the value lives on the worker. This file is mirrored byte for
byte into context-service (its Docker build context excludes factory/), guarded
by scripts/gates/mirrored_sources.txt. Change both copies in one commit.
"""
from __future__ import annotations

import math
import re
from collections import Counter

SECRET_REF_PREFIX = "secret://"
SECRET_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
# The one keyless placeholder: a worker-invented default would hide a misconfigured hosted provider.
KEYLESS_PLACEHOLDERS = frozenset({"local"})
# Supplied by the worker's GitHub identity, not by its secret store.
PLATFORM_SECRETS = frozenset({"github_token"})
# A switch such as CLAUDE_CODE_USE_API_KEY=1 carries no credential, whatever its key name ends in. Migration 063's
# comment and is_secret_literal in 061 mirror this list; change them together.
PLAIN_FLAGS = frozenset({"0", "1", "true", "false", "yes", "no", "on", "off"})

_SECRET_KEY = re.compile(r"(^|_)(key|token|secret|pass|passwd|pwd|password|auth|credentials?|cookie|pem|authorization)$")
# scheme://user:password@host, and credentials carried in a URL query string or fragment. A userinfo of the user
# alone (ssh://git@host) is a login name, not a secret, so it stays allowed. The password may hold `/` or `#`, so it
# runs to the `@`; `host:8080/x/@scope` is excluded because a digit-only run before `/?#` is a port, not a password.
# Parameter names are matched by suffix (access_token, api-key, client_secret) because spellings are unbounded.
_URL_USERINFO = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/?#\s@:]*:(?!\d+([/?#]|$))[^@\s]*@")
_URL_QUERY_SECRET = re.compile(
    r"[?&;#][^=&;#\s]*(password|passwd|pwd|pass|token|secret|key|sig|signature|auth|credentials?|cookie)=[^&;#\s]", re.I)
_TOKEN_PREFIXES = ("ghp_", "github_pat_", "gho_", "sk-", "AKIA", "-----BEGIN")
_PREFIXED_TOKEN = re.compile(r"^(xox[abp]-|Bearer\s+\S{20,})")
_JWT = re.compile(r"^eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}$")
_LONG_HEX = re.compile(r"^[0-9a-fA-F]{64,}$")
_KEY_ALPHABET = re.compile(r"^[A-Za-z0-9_-]{40,}$")
# 50,000 random 40-character base62 draws never measured under 4.18 bits per character; this floor keeps every one.
# Entropy alone cannot tell a model id from a key (ids reach 4.7); the separator share and alphabet checks do that.
_MIN_KEY_ENTROPY_BITS = 4.0
# Random base64url holds about 3% separators; model ids are hyphenated words, 11% and up. Integer math: no float edge.
_CHARS_PER_ALLOWED_SEPARATOR = 10


def parse_secret_ref(value: object) -> str | None:
    """Canonical (lowercase) name for 'secret://<name>', else None. A malformed ref is a ValueError."""
    if not isinstance(value, str) or not value.startswith(SECRET_REF_PREFIX):
        return None
    name = value[len(SECRET_REF_PREFIX):]
    if not SECRET_NAME.match(name):
        raise ValueError("malformed secret reference: expected secret://<name> with name matching [A-Za-z][A-Za-z0-9_]{0,63}")
    return name.lower()


def secret_literal_problem(key: str, value: object) -> str | None:
    """Why `key`'s value may not be stored, naming the key only — never the value. None when allowed."""
    if not isinstance(value, str) or not value or value in KEYLESS_PLACEHOLDERS or is_plain_flag(value):
        return None
    try:
        if parse_secret_ref(value) is not None:
            return None
    except ValueError as exc:
        return f"{key}: {exc}"
    if _SECRET_KEY.search(key.lower().replace("-", "_")) or _carries_credential(value):
        return f"{key} holds a literal secret; store a secret://<name> reference and put the value on the worker"
    return None


def is_plain_flag(value: object) -> bool:
    return isinstance(value, str) and value.lower() in PLAIN_FLAGS


def secret_names_in(document: object) -> frozenset[str]:
    """Every ref anywhere in a JSON-like document, plus every `required_secrets[].name`."""
    if isinstance(document, dict):
        found = _declared_names(document.get("required_secrets"))
        return found.union(*(secret_names_in(v) for v in document.values()))
    if isinstance(document, list):
        return frozenset().union(*(secret_names_in(v) for v in document))
    ref = parse_secret_ref(document)
    return frozenset() if ref is None else frozenset({ref})


def _declared_names(declarations: object) -> frozenset[str]:
    if not isinstance(declarations, list):
        return frozenset()
    names = (d.get("name") for d in declarations if isinstance(d, dict))
    return frozenset(n.lower() for n in names if isinstance(n, str) and SECRET_NAME.match(n))


def _carries_credential(value: str) -> bool:
    return _shaped_like_token(value) or bool(_URL_USERINFO.match(value) or _URL_QUERY_SECRET.search(value))


def _shaped_like_token(value: str) -> bool:
    # No "any long blob" rule: model ids and session ids look the same and were refused as keys. A value is a key
    # only when it has a known key shape, or is long, mixed-case, digit-bearing, barely hyphenated and high-entropy.
    # A `/` or `.` rules a value out of the last shape: those are model-id segments. JWTs, which have dots, match first.
    return (value.startswith(_TOKEN_PREFIXES) or bool(_PREFIXED_TOKEN.match(value))
            or bool(_JWT.match(value)) or bool(_LONG_HEX.match(value)) or _opaque_key(value))


def _opaque_key(value: str) -> bool:
    if not _KEY_ALPHABET.match(value):
        return False
    if not (any(c.isupper() for c in value) and any(c.islower() for c in value) and any(c.isdigit() for c in value)):
        return False
    separators = sum(c in "-_" for c in value)
    return separators * _CHARS_PER_ALLOWED_SEPARATOR <= len(value) and _entropy_bits(value) >= _MIN_KEY_ENTROPY_BITS


def _entropy_bits(value: str) -> float:
    """Shannon entropy per character. Migration 061 computes the same figure in SQL; change both together."""
    counts = Counter(value)
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())
