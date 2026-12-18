"""PR comment helpers for the score_pull_request_risk node."""
from __future__ import annotations

import logging
from typing import Any

from factory.github_client import GitHubClient
from factory.github_identity import signature
from factory.result import Err, Ok, Result
from factory.state import FactoryState

logger = logging.getLogger(__name__)


def post_human_review_comment(
    state: FactoryState,
    *,
    reasons: list[str],
    risk_score: float,
) -> None:
    """Post a PR comment explaining why this change needs human review."""
    repo = state.get("repo")
    pr_number = state.get("pr_number")
    if not (repo and pr_number):
        return
    match fetch_installation_token():
        case Ok(token):
            body = render_human_review_body(
                state, reasons=reasons, risk_score=risk_score, sign=signature("primary", token),
            )
            post_issue_comment(repo, pr_number, token, body)
        case Err():
            return  # warning already logged in fetch_installation_token


def fetch_installation_token() -> Result[str]:
    try:
        from factory.github_app import get_installation_token
        return Ok(get_installation_token())
    except (OSError, ValueError, RuntimeError) as exc:
        logger.warning("score_pull_request_risk: could not get installation token for PR comment: %s", exc)
        return Err(f"Token fetch failed: {exc}")


def render_human_review_body(
    state: FactoryState,
    *,
    reasons: list[str],
    risk_score: float,
    sign: str,
) -> str:
    risk_label = "🟢 Low" if risk_score < 0.3 else "🟡 Medium" if risk_score < 0.6 else "🔴 High"
    reasons_md = "\n".join(f"- {r}" for r in reasons) if reasons else "- No specific reasons recorded"
    parts = [
        "## Human review required",
        "",
        "Software Factory flagged this PR for human review before merge.",
        "",
        f"**Risk:** {risk_label} ({risk_score:.0%})",
        "",
        "**Why this needs human review:**",
        reasons_md,
    ]
    _append_optional_sections(parts, state)
    parts.append("")
    parts.append(sign)
    return "\n".join(parts)


def _append_optional_sections(parts: list[str], state: FactoryState) -> None:
    summary = (state.get("review_summary") or "").strip()
    if summary:
        parts += ["", "**Reviewer summary:**", summary]
    findings_md = _format_findings(state.get("review_findings") or [])
    if findings_md:
        parts += ["", "**Reviewer findings:**", findings_md]


def _format_findings(findings: list) -> str:
    """Render up to 10 review findings as a markdown list. Accepts dataclass or dict."""
    lines: list[str] = []
    for f in findings[:10]:
        file_ = _finding_attr(f, "file") or "?"
        line = _finding_attr(f, "line") or "?"
        desc = _finding_attr(f, "description") or _finding_attr(f, "message") or ""
        lines.append(f"- `{file_}:{line}` — {desc}")
    return "\n".join(lines)


def _finding_attr(finding: Any, name: str) -> Any:
    if hasattr(finding, name):
        return getattr(finding, name)
    if isinstance(finding, dict):
        return finding.get(name)
    return None


def post_issue_comment(repo: str, pr_number: int, token: str, body: str) -> None:
    try:
        GitHubClient(token).post_issue_comment(repo, pr_number, body)
    except Exception as exc:
        logger.warning("score_pull_request_risk: failed to post human-review comment on PR #%s: %s", pr_number, exc)
