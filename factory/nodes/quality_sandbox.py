"""The quality node's sandbox half: list changed files and run analyze_files
inside the run's Docker sandbox, where the repo lives (the worker cannot see
the sandbox's workspace path)."""

from __future__ import annotations

import json

from factory.agent_workspace import CONTAINER_WORKSPACE, exec_in_sandbox
from factory.nodes.quality_results import QualityResults


class QualityAnalysisUnavailable(Exception):
    """The analyzer itself could not run (container exec / result parse failed).

    Distinct from "code has quality violations" (a real verdict). Surfaced by
    check_code_quality_node as a GateMachineryError so the gate seam — not this node —
    decides the posture.
    """


# Runs inside the sandbox container — factory package is at /opt/factory_pkg.
_ANALYSIS_SCRIPT = """
import json, sys
from dataclasses import asdict
from factory.nodes.quality_analysis import analyze_files
print(json.dumps(asdict(analyze_files(json.loads(sys.argv[1]), json.loads(sys.argv[2])))))
"""


def analyze_in_container(
    container_id: str,
    file_paths: list[str],
    thresholds: dict[str, float],
) -> QualityResults:
    if not file_paths:
        return QualityResults(
            passed=True, violations=[], summary="No files to analyze", files_analyzed=0
        )
    result = exec_in_sandbox(
        container_id,
        [_analysis_python(container_id), "-c", _ANALYSIS_SCRIPT,
         json.dumps(file_paths), json.dumps(thresholds)],
        cwd=CONTAINER_WORKSPACE,
    )
    if result.returncode != 0:
        raise QualityAnalysisUnavailable(
            f"container execution failed: {result.stderr.strip()}"
        )
    try:
        return QualityResults.from_dict(json.loads(result.stdout))
    except QualityAnalysisUnavailable:
        # Deliberate insurance: keeps the broad `except Exception` below from
        # re-wrapping a machinery signal raised inside this try by future code.
        raise
    except Exception as exc:
        raise QualityAnalysisUnavailable(f"result parse error: {exc}") from exc


def _analysis_python(container_id: str) -> str:
    """The interpreter the image installed the analysers and factory_sdk into.

    Bare `python3` resolves via PATH at exec time, and the python/dotnet images
    put an isolated agent venv (no lizard, no factory_sdk) first, so each image
    names the right one in FACTORY_ANALYSIS_PYTHON.
    """
    result = exec_in_sandbox(container_id, ["printenv", "FACTORY_ANALYSIS_PYTHON"], cwd=CONTAINER_WORKSPACE)
    interpreter = result.stdout.strip()
    if result.returncode != 0 or not interpreter:
        raise QualityAnalysisUnavailable(
            "sandbox image declares no FACTORY_ANALYSIS_PYTHON, so the quality "
            "analysis interpreter is unknown")
    return interpreter
