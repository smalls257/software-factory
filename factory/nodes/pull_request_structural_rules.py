"""Deterministic merge-policy rules that decide whether a pull request escalates.

Prevents a God Method in the risk scorer: each rule is a small pure function over
the policy, the changed files and the line count, so it is tested without git or a model.
"""

from __future__ import annotations

from factory.merge_policy import matches_any


def _check_escalate_triggers(
    policy,
    changed_files: list[str],
    lines_changed: int,
    findings: list,
) -> list[str]:
    reasons = (
        _risky_file_reasons(policy, changed_files)
        + _directory_spread_reason(policy, changed_files)
        + _high_confidence_finding_reasons(policy, findings)
    )
    custom_escalate, _ = _evaluate_custom_rules(policy.custom_rules, changed_files, lines_changed)
    return reasons + custom_escalate


def _risky_file_reasons(policy, changed_files: list[str]) -> list[str]:
    return [
        f"File `{f}` matches always-escalate pattern"
        for f in changed_files
        if matches_any(f, policy.escalate.always_escalate_patterns)
    ]


def _directory_spread_reason(policy, changed_files: list[str]) -> list[str]:
    top_dirs = {f.split("/")[0] for f in changed_files if "/" in f}
    if len(top_dirs) > policy.escalate.max_directories:
        return [
            f"Changes span {len(top_dirs)} top-level directories "
            f"(threshold: {policy.escalate.max_directories})"
        ]
    return []


def _high_confidence_finding_reasons(policy, findings: list) -> list[str]:
    threshold = policy.escalate.min_finding_confidence
    high_conf = [
        f for f in findings
        if (f.confidence if hasattr(f, "confidence") else f.get("confidence", 0)) >= threshold
    ]
    if not high_conf:
        return []
    return [
        f"{len(high_conf)} review finding(s) above confidence threshold "
        f"({threshold:.0%})"
    ]


def _check_auto_merge_blockers(
    policy,
    changed: list[str],
    lines_changed: int,
) -> list[str]:
    """Structural checks that block auto-merge without triggering full escalation.

    Custom auto_merge rules act as an explicit opt-in override — they clear
    structural blocks when the rule author has already accepted the risk.
    """
    blocked: list[str] = []

    if not policy.auto_merge.enabled:
        blocked.append("Auto-merge is disabled in policy")
    if len(changed) > policy.auto_merge.max_files_changed:
        blocked.append(f"{len(changed)} files changed (threshold: {policy.auto_merge.max_files_changed})")
    if lines_changed > policy.auto_merge.max_lines_changed:
        blocked.append(f"{lines_changed} lines changed (threshold: {policy.auto_merge.max_lines_changed})")
    if policy.auto_merge.allowed_patterns:
        disallowed = [f for f in changed if not matches_any(f, policy.auto_merge.allowed_patterns)]
        if disallowed:
            blocked.append(
                f"{len(disallowed)} file(s) outside allowed patterns: "
                + ", ".join(f"`{f}`" for f in disallowed[:3])
                + ("…" if len(disallowed) > 3 else "")
            )

    _, custom_auto_merge = _evaluate_custom_rules(policy.custom_rules, changed, lines_changed)
    if custom_auto_merge:
        return []  # explicit rule clears structural block
    return blocked


def _evaluate_custom_rules(
    rules: list,
    changed_files: list[str],
    lines_changed: int,
) -> tuple[list[str], list[str]]:
    """Return (escalate_reasons, auto_merge_reasons) from custom rules."""
    escalate: list[str] = []
    auto_merge: list[str] = []

    for rule in rules:
        condition = rule.condition
        matched = False

        file_pattern = condition.get("file_pattern")
        if file_pattern:
            if any(matches_any(f, [file_pattern]) for f in changed_files):
                matched = True
                max_lines = condition.get("max_lines")
                if max_lines and lines_changed > max_lines:
                    matched = False  # file matches but too many lines for this rule

        if matched:
            if rule.action == "escalate":
                escalate.append(f"[Rule: {rule.name}] {rule.reason}")
            else:
                auto_merge.append(f"[Rule: {rule.name}] {rule.reason}")

    return escalate, auto_merge
