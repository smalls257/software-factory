"""Merge policy model and parser.

Policy text comes from `.factory/merge-policy.yaml` on the pull request's BASE branch, fetched
from GitHub by the caller. It is never read from the run's checkout: that is the agent's own
branch, and an agent that can write its policy can switch auto-merge on for its own PR (F-05).
Orchestrator-level overrides (from state.compiled_context['merge_policy']) are
merged on top, allowing org-wide policy to override per-repo settings.

If no config file exists, a safe default policy is used (auto-merge disabled,
standard escalation patterns).
"""

from __future__ import annotations

import fnmatch
import logging
import os
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

logger = logging.getLogger(__name__)

POLICY_FILE = ".factory/merge-policy.yaml"

# Paths whose change must always reach a person, whatever the policy says: the policy itself, and
# the CI workflows that run with the repo's secrets. Not configurable, because a configurable list
# is a list the agent can edit. The leading-slash-free forms matter: fnmatch's `**/.github/**`
# does not match a top-level `.github/...`.
PROTECTED_PATTERNS = (".factory/**", "**/.factory/**", ".github/**", "**/.github/**")


class InvalidMergePolicyError(ValueError):
    """Raised when .factory/merge-policy.yaml is unparseable or fails validation.

    Visible failures > silent fallback to defaults: a malformed policy that
    silently disables auto_merge masquerades as healthy until a UAT scenario
    catches it. The run fails loudly at score_pull_request_risk instead.
    """


class AutoMergeConfig(BaseModel):
    enabled: bool = False                      # off by default — must opt in
    max_files_changed: int = 10
    max_lines_changed: int = 200
    allowed_patterns: list[str] = Field(default_factory=list)  # globs; empty = allow all


class EscalateConfig(BaseModel):
    always_escalate_patterns: list[str] = Field(default_factory=lambda: [
        "**/Dockerfile",
        "**/docker-compose*.yml",
        "**/.github/**",
        "**/terraform/**",
        "**/infrastructure/**",
        "**/*Migration*.cs",
    ])
    max_directories: int = 3                   # distinct top-level dirs before escalation
    min_finding_confidence: float = 0.85

    @model_validator(mode="after")
    def _always_escalate_protected_paths(self) -> "EscalateConfig":
        missing = [p for p in PROTECTED_PATTERNS if p not in self.always_escalate_patterns]
        self.always_escalate_patterns = [*missing, *self.always_escalate_patterns]
        return self


class SemanticReviewConfig(BaseModel):
    enabled: bool = True
    escalation_hints: list[str] = Field(default_factory=list)
    max_diff_chars: int = 8000


class CustomRule(BaseModel):
    name: str
    condition: dict[str, Any]                  # file_pattern, max_lines, etc.
    action: Literal["escalate", "auto_merge"]
    reason: str


class MergePolicy(BaseModel):
    version: int = 1
    auto_merge: AutoMergeConfig = Field(default_factory=AutoMergeConfig)
    escalate: EscalateConfig = Field(default_factory=EscalateConfig)
    semantic_review: SemanticReviewConfig = Field(default_factory=SemanticReviewConfig)
    custom_rules: list[CustomRule] = Field(default_factory=list)


def parse_merge_policy(text: str | None, source: str, override: dict | None = None) -> MergePolicy:
    """The policy from a policy file's text (None when the repo has no file) plus any override."""
    base = _policy_document(text, source)
    if override:
        base = _deep_merge(base, override)
    try:
        return MergePolicy.model_validate(base)
    except ValidationError as exc:
        raise InvalidMergePolicyError(f"Invalid merge policy at {source}: {exc}") from exc


def _policy_document(text: str | None, source: str) -> dict:
    if text is None:
        logger.info("No merge policy file at %s — using defaults", source)
        return {}
    try:
        document = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise InvalidMergePolicyError(f"Could not parse merge policy at {source}: {exc}") from exc
    logger.info("Loaded merge policy from %s", source)
    return document


def matches_any(path: str, patterns: list[str]) -> bool:
    """Return True if path matches any of the given glob patterns."""
    for pattern in patterns:
        if fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(os.path.basename(path), pattern):
            return True
    return False


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base."""
    result = dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result
