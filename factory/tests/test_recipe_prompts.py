"""Every agent recipe must render a non-empty TASK prompt.

Production incident: factory/recipes/pull_request_risk_scorer.yaml had no `prompt` key at
all. _render_recipe does Template(raw.get("prompt", "")).render(...), so PI was
sent an empty user message with a fully-populated system prompt. It had nothing
to answer, ended in 5.8s with zero turns and zero tokens, and reported success —
so score_pull_request_risk fell closed and escalated EVERY pull request to human review,
making auto_merge unreachable while looking like it worked.
"""
from __future__ import annotations

import pathlib

import pytest
import yaml

from factory.agents.backends.pi import _render_recipe

RECIPES = pathlib.Path(__file__).parent.parent / "recipes"

# Recipes driven by a role config that run an agent turn. Each must ask the
# model something; a system prompt alone is not a request.
_AGENT_RECIPES = ["pull_request_risk_scorer.yaml"]


@pytest.mark.parametrize("recipe_name", _AGENT_RECIPES)
def test_recipe_declares_a_task_prompt(recipe_name: str):
    raw = yaml.safe_load((RECIPES / recipe_name).read_text())
    assert raw.get("prompt"), (
        f"{recipe_name} has no `prompt` key — PI would receive an empty user "
        "message and return nothing"
    )


def test_risk_scoring_prompt_carries_the_diff():
    # The diff is per-invocation data, so it belongs in the task prompt rather
    # than the system prompt — that is what makes the turn a question.
    _system, task = _render_recipe(
        "pull_request_risk_scorer.yaml",
        {"diff": "diff --git a/Money.cs b/Money.cs\n-rate = 0.1\n+rate = 0.9",
         "hints": "", "retry_message": ""},
    )
    assert task.strip(), "pull_request_risk_scorer rendered an empty task prompt"
    assert "rate = 0.9" in task, "the diff never reached the model's task prompt"
