#!/usr/bin/env python3
"""SF-CI-R001 — the merge chokepoint has not drifted from its committed intent.

Violation prevented: Paper Tiger. Every other gate in this catalog is advisory
until merge REQUIRES a green check. If the required-status-checks rule is quietly
removed, or the admin bypass is widened back to 'always', all of it silently
reverts to decoration — and nothing in the repository would show it, because the
workflow file and every rule file would still look correct.

That is why this reads the LIVE ruleset rather than any file in the tree: the
thing that can drift is not in the tree at all.

DELIBERATELY SCHEDULED, NEVER PER-PR. It needs network and a token, so wiring it
into the PR path would make an unrelated PR fail on a GitHub outage — and a gate
that fails for reasons the author cannot act on is the fastest way to teach
bypass culture.

Usage: python scripts/gates/check_ruleset_drift.py [--repo OWNER/NAME]
Requires: gh CLI authenticated, or GH_TOKEN in the environment.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

RULESET_ID = 14852325
DESIRED = Path(__file__).resolve().parent / "ruleset.json"

# The required check's context string must match the JOB NAME in ci.yml exactly.
# A typo here does not fail loudly — GitHub simply waits forever for a check that
# never reports, and the branch stays unmergeable OR (worse, if the rule is
# absent) merges freely. Both failure modes are silent, hence this check.
REQUIRED_CONTEXT = "CI gate (all services)"


def _default_repo() -> str:
    # No owner is baked in: a fork or a transfer would otherwise audit someone else's ruleset.
    # GITHUB_REPOSITORY is set in Actions; locally, ask gh which repo this checkout is.
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    proc = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        sys.exit(f"no --repo given and gh could not name this repository:\n{proc.stderr.strip()}")
    return proc.stdout.strip()


def _live(repo: str) -> dict:
    proc = subprocess.run(
        ["gh", "api", f"repos/{repo}/rulesets/{RULESET_ID}"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        sys.exit(f"could not read ruleset {RULESET_ID} from {repo}:\n{proc.stderr.strip()}")
    return json.loads(proc.stdout)


def _enforcement_problems(live: dict) -> list[str]:
    if live.get("enforcement") == "active":
        return []
    return [f"enforcement is {live.get('enforcement')!r}, not 'active' — the whole ruleset is inert."]


_NO_STATUS_RULE = (
    "NO required_status_checks rule. Every CI job is advisory: a red PR can "
    "be merged. This is the single line that decides whether the guardrail "
    "catalog has teeth.\n"
    "    Fix: gh api -X PUT repos/%s/rulesets/%d --input scripts/gates/ruleset.json"
)
_MISSING_CONTEXT = (
    "required checks are {contexts}, missing {required!r}.\n"
    "    That string must match the job NAME in .github/workflows/ci.yml "
    "exactly; a mismatch means the gate waits on a check that never reports."
)


def _status_check_problems(rules_by_type: dict, repo: str) -> list[str]:
    status_rule = rules_by_type.get("required_status_checks")
    if status_rule is None:
        return [_NO_STATUS_RULE % (repo, RULESET_ID)]
    checks = status_rule.get("parameters", {}).get("required_status_checks", [])
    contexts = {c.get("context") for c in checks}
    if REQUIRED_CONTEXT in contexts:
        return []
    return [_MISSING_CONTEXT.format(contexts=sorted(contexts), required=REQUIRED_CONTEXT)]


def _bypass_problems(live: dict) -> list[str]:
    return [
        f"bypass actor {actor.get('actor_type')} id={actor.get('actor_id')} has "
        f"bypass_mode 'always'. On a single-operator repo the operator IS the "
        f"admin, so a required check with an always-bypass for the sole "
        f"committer is theatre.\n"
        f"    Fix: narrow to 'pull_request' (emergency direct pushes stay "
        f"possible; merging a red PR does not)."
        for actor in live.get("bypass_actors", [])
        if actor.get("bypass_mode") == "always"
    ]


def _drift_problems(live: dict, repo: str) -> list[str]:
    rules_by_type = {r["type"]: r for r in live.get("rules", [])}
    no_pull_request = ["no pull_request rule — changes can land without a PR at all."]
    return [
        *_enforcement_problems(live),
        *_status_check_problems(rules_by_type, repo),
        *(no_pull_request if "pull_request" not in rules_by_type else []),
        *_bypass_problems(live),
    ]


def _report_drift(problems: list[str]) -> int:
    print("SF-CI-R001: the merge chokepoint has drifted from committed intent.\n", file=sys.stderr)
    for problem in problems:
        print(f"  * {problem}\n", file=sys.stderr)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=None, help="OWNER/NAME; defaults to this repository")
    args = parser.parse_args()
    if not DESIRED.exists():
        sys.exit(f"missing {DESIRED} — nothing to compare against")
    repo = args.repo or _default_repo()
    problems = _drift_problems(_live(repo), repo)
    if problems:
        return _report_drift(problems)
    print("SF-CI-R001: OK — required status check present, no always-bypass, enforcement active.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
