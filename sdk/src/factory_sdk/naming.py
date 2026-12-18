"""Naming rules N1-N8 for library items (actions, agents, loops, skills, prompts).

Pure and I/O-free so the same rules run in the CLI linter, in tests and in
any future publish-time check. A name that tells a reader nothing forces them
to open the code (Forensic Coding); executable rules replace convention.
"""

from __future__ import annotations

import re
from collections.abc import Sequence, Set
from dataclasses import dataclass

KINDS = ("action", "agent", "loop", "skill", "prompt")

_UNDERSCORE_KINDS = ("action", "agent", "loop")
_UNDERSCORE_PATTERN = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
_HYPHEN_PATTERN = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
# Each token names a past accident: test leftovers and filler verbs that say nothing.
BANNED_TOKENS = frozenset({"uat", "pw", "tmp", "node", "helper", "handle", "process"})
_TOKEN_SPLIT = re.compile(r"[_-]")
_TITLE_MIN, _TITLE_MAX = 3, 40
_DESCRIPTION_MIN = 40


@dataclass(frozen=True)
class NamingProblem:
    kind: str
    name: str
    rule: str
    message: str


def _tokens(name: str) -> list[str]:
    return [token for token in _TOKEN_SPLIT.split(name) if token]


def _problem(kind: str, name: str, rule: str, message: str) -> list[NamingProblem]:
    return [NamingProblem(kind, name, rule, message)]


def check_name(kind: str, name: str) -> list[NamingProblem]:
    """N1 to N4 for one name."""
    return [
        *_check_shape(kind, name),
        *_check_banned_tokens(kind, name),
        *_check_noise_tokens(kind, name),
        *_check_action_token_count(kind, name),
    ]


def _check_shape(kind: str, name: str) -> list[NamingProblem]:
    uses_underscores = kind in _UNDERSCORE_KINDS
    pattern = _UNDERSCORE_PATTERN if uses_underscores else _HYPHEN_PATTERN
    if pattern.match(name):
        return []
    joiner = "underscores" if uses_underscores else "hyphens"
    return _problem(kind, name, "N1", f"must be lowercase words joined by {joiner}")


def _check_banned_tokens(kind: str, name: str) -> list[NamingProblem]:
    banned = sorted(set(_tokens(name)) & BANNED_TOKENS)
    if not banned:
        return []
    return _problem(kind, name, "N2", f"contains banned word(s): {', '.join(banned)}")


def _check_noise_tokens(kind: str, name: str) -> list[NamingProblem]:
    tokens = _tokens(name)
    problems: list[NamingProblem] = []
    if any(re.fullmatch(r"[0-9]{4,}", t) or re.fullmatch(r"test[0-9]+", t) for t in tokens):
        problems.append(NamingProblem(kind, name, "N3", "contains a run id or test counter"))
    if tokens and tokens[-1] == "test":
        problems.append(NamingProblem(kind, name, "N3", "must not end with 'test'"))
    return problems


def _check_action_token_count(kind: str, name: str) -> list[NamingProblem]:
    if kind != "action" or len(_tokens(name)) >= 2:
        return []
    return _problem(kind, name, "N4", "action names need a verb and an object (two words at least)")


def check_title(kind: str, name: str, title: str | None) -> list[NamingProblem]:
    """N6."""
    if title is None or not (_TITLE_MIN <= len(title) <= _TITLE_MAX):
        return _problem(kind, name, "N6", f"title must be {_TITLE_MIN} to {_TITLE_MAX} characters")
    if not title[0].isupper():
        return _problem(kind, name, "N6", "title must start with an uppercase letter")
    if "_" in title:
        return _problem(kind, name, "N6", "title must not contain underscores")
    return []


def check_description(kind: str, name: str, description: str | None) -> list[NamingProblem]:
    """N7."""
    text = description or ""
    missing = [p for p in ("Use when", "Do not use") if p not in text]
    if len(text) >= _DESCRIPTION_MIN and not missing:
        return []
    reason = f"description needs {_DESCRIPTION_MIN}+ characters with 'Use when' and 'Do not use'"
    return _problem(kind, name, "N7", reason)


def check_check_prefix(name: str, writes: Sequence[str]) -> list[NamingProblem]:
    """N5: the check_ prefix and the check_outcome write travel together."""
    has_prefix = name.startswith("check_")
    writes_outcome = "check_outcome" in writes
    if has_prefix == writes_outcome:
        return []
    reason = "check_ names must write check_outcome" if has_prefix else "only check_ actions may write check_outcome"
    return _problem("action", name, "N5", reason)


def check_not_retired(kind: str, name: str, retired: Set[tuple[str, str]]) -> list[NamingProblem]:
    """N8: the registry revives an inactive name at version + 1, so retired names must stay retired."""
    if (kind, name) not in retired:
        return []
    return _problem(kind, name, "N8", "name is retired (scripts/gates/retired_names.txt); pick a new one")


def parse_retired_names(text: str) -> set[tuple[str, str]]:
    retired: set[tuple[str, str]] = set()
    for line in text.splitlines():
        content = line.split("#", 1)[0].split()
        if not content:
            continue
        if len(content) != 2 or content[0] not in KINDS:
            raise ValueError(f"retired names: expected '<kind> <name>', got {line!r}")
        retired.add((content[0], content[1]))
    return retired
