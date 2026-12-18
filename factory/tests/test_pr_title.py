"""A pull request title must describe the change, not the goal's scaffolding.

Observed in the repository history: PRs literally titled "[Agent] feat: ## Goal".
The title was the goal text's first line verbatim, and goals written with
markdown structure begin with a heading. The heading is formatting, not content.
"""
from __future__ import annotations

import pytest

from factory.pull_request_title import title_from_task


def test_markdown_heading_is_not_the_title():
    task = "## Goal\n\nAdd a GET /api/health endpoint returning {\"status\":\"ok\"}.\n"
    assert title_from_task(task) == 'Add a GET /api/health endpoint returning {"status":"ok"}.'


def test_plain_first_line_is_used_unchanged():
    task = "Add request logging middleware\n\nDetails follow."
    assert title_from_task(task) == "Add request logging middleware"


@pytest.mark.parametrize("label", ["## Goal", "# Objective", "**Summary**", "### Task"])
def test_generic_section_labels_are_skipped(label: str):
    # A bare section label describes the document, never the change.
    title = title_from_task(f"{label}\n\nImplement the widget exporter.")
    assert title == "Implement the widget exporter."


def test_bullet_and_quote_markers_are_stripped():
    assert title_from_task("- Add a readiness probe") == "Add a readiness probe"
    assert title_from_task("> Add a readiness probe") == "Add a readiness probe"


def test_heading_with_real_content_is_kept():
    # "## Add caching" is a heading, but it IS the description — keep it.
    assert title_from_task("## Add caching to the price service") == "Add caching to the price service"


def test_title_is_bounded():
    assert len(title_from_task("x" * 500)) <= 200


def test_never_returns_empty():
    # A goal that is nothing but scaffolding still needs some title.
    assert title_from_task("## Goal\n\n").strip()
    assert title_from_task("").strip()
