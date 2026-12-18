"""Generic agent prompt template renderer."""

from __future__ import annotations

from typing import Any

from factory.agents.prompt_templates import render_prompt_template


def render_task_prompt(template: str, state: dict[str, Any]) -> str:
    """Render a sandboxed Jinja2 task prompt template with state fields as variables."""
    return render_prompt_template(template, state)
