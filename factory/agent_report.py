"""What a loop agent was told, and what it reported back.

Violations prevented: Black Box and Silent Fallback. An agent's submit tool writes a
structured report, but the loop used to discard it: a coder that said "cannot_proceed"
counted as a success, and a reviewer's verdict never reached the next step.
"""

from __future__ import annotations

from typing import Any

from factory.agent_workspace.dispatcher import CONTAINER_WORKSPACE
from factory.failure_category import AGENT_CAPABILITY
from factory.generic_executor import render_task_prompt
from factory.repo_prompt_files import load_agents_md, load_policies
from factory.runtime_artifacts import _ARTIFACT_MARKER

BLOCKED_STATUSES = frozenset({"cannot_proceed", "blocked"})


def render_system_prompt(template: str, state: dict[str, Any]) -> str:
    """Fill in the prompt's placeholders. Appended skill text is content, not a template, so it stays as is."""
    own_text, marker, skills = template.partition(_ARTIFACT_MARKER)
    if "{{" not in own_text and "{%" not in own_text:
        return template
    workspace, container_id = state.get("workspace") or "", state.get("container_id")
    context = {**as_agent_sees_it(state), "agents_md": load_agents_md(workspace, container_id),
               "policies": load_policies(workspace, container_id)}
    return render_task_prompt(own_text, context) + marker + skills


def as_agent_sees_it(state: dict[str, Any]) -> dict[str, Any]:
    """`workspace` is a path on the worker. In a sandbox the same files are mounted somewhere else."""
    return {**state, "workspace": CONTAINER_WORKSPACE} if state.get("container_id") else state


def reported(role: str, report: dict[str, Any]) -> dict[str, Any]:
    """The state patch for an agent's report, with an error when the agent could not do the work."""
    return {"agent_report": report or None, **blocked_error(role, report)}


def blocked_error(role: str, report: dict[str, Any]) -> dict[str, Any]:
    """An error patch when the agent itself says it could not do the work; empty otherwise."""
    if report.get("status") not in BLOCKED_STATUSES:
        return {}
    reason = report.get("blocker") or report.get("summary") or "no reason given"
    return {"error": f"{role} could not finish: {reason}", "error_category": AGENT_CAPABILITY}
