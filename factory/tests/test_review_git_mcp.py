"""The reviewer's git server, driven over stdio as an engine drives it."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / "mcp_servers" / "review_git_mcp.py"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


def _branch_with_one_change(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "main.py").write_text("print('v1')\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "main.py").write_text("print('v2')\n")
    _git(repo, "commit", "-q", "-am", "change the greeting")
    return repo


def _session(repo: Path, *calls: dict) -> list[dict]:
    requests = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}},
                *({"jsonrpc": "2.0", "id": i + 1, "method": "tools/call", "params": call} for i, call in enumerate(calls))]
    stdin = "".join(json.dumps(r) + "\n" for r in requests)
    out = subprocess.run([sys.executable, str(SERVER)], input=stdin, capture_output=True, text=True,
                         env={"FACTORY_REVIEW_REPO": str(repo), "PATH": "/usr/bin:/bin:/usr/local/bin"}, check=True)
    return [json.loads(line)["result"] for line in out.stdout.splitlines()][1:]


def test_get_diff_and_get_log_show_only_what_the_branch_changed(tmp_path):
    repo = _branch_with_one_change(tmp_path)
    diff, log = _session(repo, {"name": "get_diff", "arguments": {}}, {"name": "get_log", "arguments": {}})
    assert "+print('v2')" in diff["content"][0]["text"] and not diff["isError"]
    assert "change the greeting" in log["content"][0]["text"] and "base" not in log["content"][0]["text"]


def test_a_failed_git_call_is_an_error_never_an_empty_diff(tmp_path):
    """Silent Fallback guard: a repo without origin/main must not read as "no changes"."""
    repo = tmp_path / "bare"
    repo.mkdir()
    _git(repo, "init", "-q")
    [diff] = _session(repo, {"name": "get_diff", "arguments": {}})
    assert diff["isError"] and "failed" in diff["content"][0]["text"]
