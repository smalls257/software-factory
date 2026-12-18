"""Single-role runner — runs one pipeline role in isolation.

This is the feedback-loop tool. Run a role against a workspace without
Temporal, without the orchestrator, without anything slow.

Usage::

    python -m factory.scripts.run_role reviewer tests/fixtures/tasks/review_simple.json \\
        --workspace /tmp/my-repo \\
        --fake-model http://127.0.0.1:9876/v1

    # Real model (e.g. for pre-commit check):
    python -m factory.scripts.run_role reviewer tests/fixtures/tasks/review_simple.json \\
        --workspace /path/to/real/repo

Output: JSON result to stdout, PI event stream to stderr.
Exit code: 0 on success, 1 on failure.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path


def _build_env(fake_model_url: str | None) -> dict:
    env = dict(os.environ)
    env.setdefault("FACTORY_ISOLATION", "none")
    if fake_model_url:
        env["PI_BASE_URL"] = fake_model_url
        env.setdefault("PI_MODEL", "fake-model")
        env.setdefault("OPENAI_API_KEY", "fake-key")
    return env


def _resolve_workspace(task: dict, workspace_arg: str | None) -> str:
    if workspace_arg:
        return workspace_arg
    if "workspace" in task:
        return task["workspace"]
    return tempfile.mkdtemp(prefix="factory-run-role-")


def run_role(
    task_path: str,
    *,
    workspace: str | None = None,
    fake_model_url: str | None = None,
    task_id: str | None = None,
    artifacts_base_dir: str | None = None,
) -> dict:
    """Run a role from a task JSON file. Returns the raw PIResult as a dict.

    When task_id is provided, writes a full artifact directory under
    artifacts_base_dir (default: run-artifacts/).
    """
    from factory.agents.backends.pi import run_pi, set_output_callback

    with open(task_path) as f:
        task = json.load(f)

    recipe = task.get("recipe")
    if not recipe:
        raise ValueError(f"task JSON must have a 'recipe' field: {task_path}")

    resolved_workspace = _resolve_workspace(task, workspace)
    params = {**task.get("params", {}), "workspace": resolved_workspace}
    env = _build_env(fake_model_url)

    sink = None
    if task_id:
        from factory.artifacts import ArtifactsSink
        role = Path(task_path).stem
        sink = ArtifactsSink.for_task(task_id, role, base_dir=artifacts_base_dir)

    def _on_event(event: dict) -> None:
        event_type = event.get("type")
        if event_type == "message_update":
            inner = event.get("assistantMessageEvent") or {}
            if inner.get("type") == "text_delta":
                sys.stderr.write(inner.get("delta", ""))
                sys.stderr.flush()
        elif event_type in ("tool_execution_start", "tool_execution_end"):
            name = event.get("toolName", "tool")
            sys.stderr.write(f"\n[{event_type}] {name}\n")
            sys.stderr.flush()

    set_output_callback(_on_event)

    result = run_pi(
        recipe_name=recipe,
        params=params,
        container_id=None,
        workspace=resolved_workspace,
        env=env,
        artifacts_sink=sink,
    )

    return {
        "succeeded": result.succeeded,
        "status": result.status,
        "tokens": result.tokens,
        "text": result.text,
        "returncode": result.returncode,
        "artifacts_dir": str(sink.root) if sink else None,
    }


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a single pipeline role in isolation")
    parser.add_argument("task_json", help="Path to task JSON file")
    parser.add_argument("--workspace", default=None, help="Workspace directory (overrides task JSON)")
    parser.add_argument("--fake-model", default=None, metavar="URL",
                        help="Point PI at a fake model server (e.g. http://127.0.0.1:9876/v1)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    result = run_role(
        args.task_json,
        workspace=args.workspace,
        fake_model_url=args.fake_model,
    )
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["succeeded"] else 1)


if __name__ == "__main__":
    main()
