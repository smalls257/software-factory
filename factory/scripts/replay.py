"""Replay a previous role invocation from its artifact directory.

Reads meta.json from the artifact directory, reconstructs the PI invocation,
and re-runs it. Useful for debugging failed runs without re-creating context.

Usage::

    python -m factory.scripts.replay <task_id> \\
        [--artifacts-dir run-artifacts/] \\
        [--workspace /path/to/repo] \\
        [--out-task-id replay-001] \\
        [--fake-model http://127.0.0.1:9876/v1]

Output: JSON result to stdout (same shape as run_role).
Exit code: 0 on success, 1 on failure.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path


def replay(
    task_id: str,
    *,
    artifacts_dir: str | None = None,
    workspace: str | None = None,
    fake_model_url: str | None = None,
    out_task_id: str | None = None,
) -> dict:
    """Replay a role run from its artifact directory. Returns a result dict.

    When out_task_id is provided, the replay run writes its own artifact
    directory so callers can diff rendered inputs between the two runs.
    """
    from factory.scripts.run_role import run_role

    base = Path(artifacts_dir or "run-artifacts")
    artifact_path = base / task_id

    if not artifact_path.exists():
        raise FileNotFoundError(
            f"No artifact directory for task_id={task_id!r}: {artifact_path}"
        )

    meta = json.loads((artifact_path / "meta.json").read_text())
    recipe = meta["recipe"]
    stored_params = meta.get("params", {})

    # Prefer caller-supplied workspace over what was stored in the original run.
    resolved_workspace = workspace or stored_params.get("workspace") or tempfile.mkdtemp(
        prefix="factory-replay-"
    )

    task_data = {
        "recipe": recipe,
        "params": {**stored_params, "workspace": resolved_workspace},
    }

    # Write a temporary task JSON inside the original artifact dir.
    task_file = artifact_path / "_replay_task.json"
    task_file.write_text(json.dumps(task_data))

    try:
        return run_role(
            str(task_file),
            workspace=resolved_workspace,
            fake_model_url=fake_model_url,
            task_id=out_task_id,
            artifacts_base_dir=str(base) if out_task_id else None,
        )
    finally:
        task_file.unlink(missing_ok=True)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Replay a previous role run from its artifact directory"
    )
    parser.add_argument("task_id", help="Task ID to replay (must exist in artifacts dir)")
    parser.add_argument(
        "--artifacts-dir", default=None,
        help="Base artifacts directory (default: run-artifacts/)",
    )
    parser.add_argument(
        "--workspace", default=None,
        help="Workspace directory (overrides stored path)",
    )
    parser.add_argument(
        "--out-task-id", default=None,
        help="Task ID for the replay run's own artifact dir (optional)",
    )
    parser.add_argument(
        "--fake-model", default=None, metavar="URL",
        help="Point PI at a fake model server (e.g. http://127.0.0.1:9876/v1)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    result = replay(
        args.task_id,
        artifacts_dir=args.artifacts_dir,
        workspace=args.workspace,
        fake_model_url=args.fake_model,
        out_task_id=args.out_task_id,
    )
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["succeeded"] else 1)


if __name__ == "__main__":
    main()
