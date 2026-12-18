"""Whether GitHub still wants a human review before a pull request may merge.

Violation prevented: Silent Fallback. An admin's token can merge past a missing required review,
which would pass the factory's own review off as the human approval GitHub never got. The
answer comes from GitHub's own `reviewDecision`, not from a flag the operator has to keep true.
"""

from __future__ import annotations

from typing import Any

import httpx

AWAITING_HUMAN_REVIEW = "awaiting required human review"

_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) { reviewDecision } }
}
"""


def awaiting_review_patch() -> dict[str, Any]:
    """Not a failure: the run is done with the pull request, and a person has to finish it."""
    return {"pr_merged": False, "pr_outcome": AWAITING_HUMAN_REVIEW}


def review_still_required(repo: str, pr_number: int, headers: dict) -> bool:
    """True when branch protection requires an approving review that has not been given.

    Raises when GitHub will not say, because merging on a guess is the one wrong answer."""
    owner, name = repo.split("/", 1)
    resp = httpx.post(
        "https://api.github.com/graphql",
        headers=headers,
        json={"query": _QUERY, "variables": {"owner": owner, "name": name, "number": pr_number}},
        timeout=15,
    )
    return _decision_from(resp, pr_number) == "REVIEW_REQUIRED"


def _decision_from(resp: httpx.Response, pr_number: int) -> str | None:
    body = resp.json() if resp.is_success else {}
    pull_request = (((body.get("data") or {}).get("repository") or {}).get("pullRequest"))
    if pull_request is None:
        detail = body.get("errors") or resp.text[:200]
        raise RuntimeError(f"GitHub did not report the review status of PR #{pr_number}: {detail}")
    return pull_request.get("reviewDecision")


def awaiting_review_comment(sign: str) -> str:
    return (
        f"## {AWAITING_HUMAN_REVIEW.capitalize()}\n\n"
        "This repository requires an approving review before a pull request can merge, and none has "
        "been given. Software Factory left the pull request open and did not merge it. Approval at "
        "the Software Factory gate or by the factory's own review does not count as a GitHub review.\n\n"
        "Review and approve it on GitHub to finish.\n\n"
        f"{sign}"
    )
