"""Pure state construction helpers.

Builds the initial FactoryState from CLI args or programmatic input.
No I/O, no side effects — just data assembly.
"""
from __future__ import annotations

import json
import os
import re
import time
from argparse import Namespace

from factory.state import FactoryState, RunStatus


def slugify(text: str) -> str:
    """Convert text to a git-safe branch name segment."""
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def build_branch_name(jira_key: str | None, task_desc: str, task_id: str | None) -> str:
    if jira_key:
        slug = slugify(task_desc[:40])
        branch = f"agent/{jira_key}-{slug}"
        return branch[:60]
    if task_id is None:
        raise ValueError("task_id is required when jira_key is absent")
    return f"agent/{task_id}/{slugify(task_desc[:30])}"


def load_context_file(path: str | None) -> dict | None:
    """Load compiled context JSON from a temp file written by the orchestrator.

    Absent is a legitimate, quiet outcome: no path, or nothing at that path
    yet, means the orchestrator simply didn't compile context for this run.
    A present-but-unreadable file is a different failure — silently treating
    it as "no context" would hide a real defect (a truncated write, bad
    permissions, disk full) behind a run that looks like it had none. That
    ambiguity is exactly what leaves an operator debugging the wrong layer.
    """
    if not path:
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Compiled context file at {path} is present but unreadable/corrupt: {exc}"
        ) from exc


def build_initial_state(args: Namespace) -> FactoryState:
    return FactoryState(
        task=args.task,
        repo=args.repo,
        workspace=args.workspace or os.path.join("/workspace", args.repo),
        branch=build_branch_name(
            getattr(args, "jira_issue_key", None),
            args.task,
            str(args.task_id) if args.task_id is not None else None,
        ),
        attempt=1,
        gate_passed=False,
        review_passed=False,
        error=None,
        review_findings=[],
        gate_failures=[],
        pr_url=None,
        container_id=None,
        trace_id=None,
        task_id=args.task_id,
        github_issue_number=getattr(args, "github_issue_number", None),
        session_id=args.run_id or args.task_id,
        status=RunStatus.PENDING,
        total_duration_ms=0,
        start_ms=time.monotonic_ns() // 1_000_000,
        blueprint=args.blueprint,
        compiled_context=load_context_file(args.context_file),
    )
