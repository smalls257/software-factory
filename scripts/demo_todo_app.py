"""Build a small todo web app from scratch with the factory, start to finish.

Creates a new GitHub repository, files the issues in docs/examples/todo-app/issues as written
(design happens outside the factory), registers the project, then has the factory build each
issue in order: code, tests, checks, pull request, review and merge. Each issue builds on the
one before, so the next one starts only after the previous pull request is merged.

    .venv/bin/python scripts/demo_todo_app.py --owner <github-user-or-org> [--name todo-app]

Needs: the stack up (`factory dev`) and a model bound (`factory setup-model`). It talks to GitHub
with the GITHUB_TOKEN from .env, the same token the factory uses, so nothing else needs installing.
"""
from __future__ import annotations

import argparse
import base64
import sys
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
ISSUES_DIR = REPO_ROOT / "docs" / "examples" / "todo-app" / "issues"
GITHUB = "https://api.github.com"
ORCHESTRATOR = "http://localhost:5085"
CONTEXT_SERVICE = "http://localhost:8090"
LOOP = "build_feature"
# The demo repo opts in to auto-merge so small, clean changes merge without a person. Anything
# larger, or a reviewer's objection, still stops at the approval gate in the Studio.
MERGE_POLICY = "auto_merge:\n  enabled: true\n  max_files_changed: 10\n  max_lines_changed: 300\n"
POLL_SECONDS = 10
RUN_TIMEOUT_SECONDS = 45 * 60
TERMINAL = {"Completed", "Failed", "Cancelled"}


def main() -> int:
    args = _parse_args()
    keys = _read_env(REPO_ROOT / ".env")
    repo = f"{args.owner}/{args.name}"
    started = time.monotonic()
    github = httpx.Client(base_url=GITHUB, timeout=30, headers={
        "Authorization": f"Bearer {keys['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"})
    _create_repo(github, args.owner, args.name)
    issues = [_file_issue(github, repo, path) for path in sorted(ISSUES_DIR.glob("*.md"))]
    loop_ref = _latest_loop_ref(keys["CONTEXT_SERVICE_API_KEY"])
    orchestrator = httpx.Client(base_url=ORCHESTRATOR, headers={"X-Api-Key": keys["ORCHESTRATOR_API_KEY"]}, timeout=30)
    _register_project(orchestrator, args.name, repo)
    for number, title in issues:
        if not _build_issue(orchestrator, github, repo, args.name, loop_ref, number, title, _studio_url(keys)):
            return 1
    _say(f"All {len(issues)} issues merged in {_minutes(started)}. Try it:")
    _say(f"  git clone https://github.com/{repo} && cd {args.name}")
    _say("  pip install -r requirements.txt && uvicorn todo_app.main:app")
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--owner", required=True, help="GitHub user or org that will own the new repo")
    parser.add_argument("--name", default="todo-app", help="name of the new repo and factory project")
    return parser.parse_args()


def _read_env(path: Path) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.startswith("#"))
    env = {key.strip(): value.strip() for key, value in pairs}
    missing = [k for k in ("ORCHESTRATOR_API_KEY", "CONTEXT_SERVICE_API_KEY", "GITHUB_TOKEN") if not env.get(k)]
    if missing:
        sys.exit(f"{path} has no value for {', '.join(missing)}; run `factory init` first")
    return env


def _create_repo(github: httpx.Client, owner: str, name: str) -> None:
    """A repo with a first commit on main: a clone of an empty repo has no main to branch from."""
    _say(f"Creating {owner}/{name} ...")
    is_org = github.get(f"/users/{owner}").raise_for_status().json()["type"] == "Organization"
    body = {"name": name, "private": True, "auto_init": True, "description": "Todo app built by the software factory"}
    github.post(f"/orgs/{owner}/repos" if is_org else "/user/repos", json=body).raise_for_status()
    _add_file(github, f"{owner}/{name}", ".gitignore", "__pycache__/\n*.egg-info/\n.pytest_cache/\n.venv/\n*.db\n")
    _add_file(github, f"{owner}/{name}", ".factory/merge-policy.yaml", MERGE_POLICY)


def _add_file(github: httpx.Client, repo: str, path: str, text: str) -> None:
    body = {"message": f"Add {path}", "content": base64.b64encode(text.encode()).decode(), "branch": "main"}
    github.put(f"/repos/{repo}/contents/{path}", json=body).raise_for_status()


def _file_issue(github: httpx.Client, repo: str, path: Path) -> tuple[int, str]:
    title, _, body = path.read_text().partition("\n")
    issue = github.post(f"/repos/{repo}/issues", json={"title": title.strip(), "body": body.strip()}).raise_for_status().json()
    _say(f"  filed #{issue['number']} {title.strip()}")
    return issue["number"], title.strip()


def _studio_url(keys: dict[str, str]) -> str:
    """The Studio follows FACTORY_UI_PORT, which a dev sets when port 3000 is already taken."""
    return f"http://localhost:{keys.get('FACTORY_UI_PORT') or '3000'}"


def _latest_loop_ref(context_key: str) -> str:
    loops = httpx.get(f"{CONTEXT_SERVICE}/loops", headers={"X-Api-Key": context_key}, timeout=30).raise_for_status().json()
    version = next(loop["latest_version"] for loop in loops if loop["name"] == LOOP)
    return f"{LOOP}@{version}"


def _register_project(orchestrator: httpx.Client, name: str, repo: str) -> None:
    body = {"name": name, "description": "Todo web app demo", "repo": {"repo": repo, "techStack": "python"}}
    orchestrator.post("/api/projects", json=body).raise_for_status()
    _say(f"Registered project {name}")


def _build_issue(orchestrator: httpx.Client, github: httpx.Client, repo: str, project: str, loop_ref: str, number: int,
                 title: str, studio_url: str) -> bool:
    started = time.monotonic()
    _say(f"Building #{number} {title} with {loop_ref} ...")
    body = {"project": project, "loop": loop_ref, "params": {"stack": "python"}, "post_comment": True}
    submitted = orchestrator.post(f"/api/github/{repo}/issues/{number}/run", json=body)
    if not submitted.is_success:
        _say(f"  refused ({submitted.status_code}): {submitted.text}")
        return False
    run = _wait_for_run(orchestrator, submitted.json()["run_id"], studio_url)
    merged = run["status"] == "Completed" and run.get("prUrl") and _pr_merged(github, repo, run["prUrl"])
    _say(f"  {run['status']} in {_minutes(started)}: {run.get('prUrl') or run.get('failureReason') or run.get('error')}")
    return bool(merged)


def _wait_for_run(orchestrator: httpx.Client, run_id: str, studio_url: str) -> dict:
    # The timeout bounds the factory's own work; time spent waiting on a person does not count against it.
    working_left, announced_gate = RUN_TIMEOUT_SECONDS, False
    while working_left > 0:
        run = orchestrator.get(f"/api/runs/{run_id}").raise_for_status().json()
        if run["status"] in TERMINAL:
            return run
        at_gate = run["status"] == "WaitingGate"
        if at_gate and not announced_gate:
            _say(f"  waiting for your approval: {run.get('prUrl')} (approve or reject it in the Studio, {studio_url})")
        announced_gate = at_gate
        working_left -= 0 if at_gate else POLL_SECONDS
        time.sleep(POLL_SECONDS)
    sys.exit(f"run {run_id} did not finish within {RUN_TIMEOUT_SECONDS // 60} minutes")


def _pr_merged(github: httpx.Client, repo: str, pr_url: str) -> bool:
    number = pr_url.rstrip("/").rsplit("/", 1)[1]
    return github.get(f"/repos/{repo}/pulls/{number}").raise_for_status().json()["merged"] is True


def _minutes(since: float) -> str:
    elapsed = int(time.monotonic() - since)
    return f"{elapsed // 60}m {elapsed % 60:02d}s"


def _say(line: str) -> None:
    print(line, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
