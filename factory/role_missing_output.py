"""Explanations for a role whose extension wrote no output file.

Prevents a Black Box: an absent handoff file is reported with its most probable
cause, the directory contents and what the model said instead.
"""

from __future__ import annotations

from pathlib import Path

from factory.agent_workspace import exec_in_sandbox
from factory.failure_category import AGENT_CAPABILITY, INFRA, UNKNOWN

_MAX_PRESERVED_PAYLOAD_CHARS = 2000


def _missing_output_error(
    output_path: Path,
    tool_validation_errors: list[str],
    provider_errors: list[str],
    assistant_text: str = "",
    container_id: str | None = None,
) -> tuple[str, str]:
    """Name why the extension wrote no output file, most explanatory cause first.

    A failed provider call outranks everything: the model was never reached, so any later
    branch would be a guess layered on a known answer. With no known cause the fallback names
    both possibilities rather than fabricating one. Returns (category, message).
    """
    directory = output_path.parent
    listing = _directory_listing(directory, container_id)
    if provider_errors:
        category = INFRA
        cause = "the model was never reached: " + "; ".join(provider_errors)
    elif tool_validation_errors:
        category = AGENT_CAPABILITY
        cause = "PI rejected the tool call before the extension ran: " + "; ".join(
            tool_validation_errors
        )
    else:
        category = UNKNOWN
        cause = (
            "cause unknown: either the extension's tool was never invoked, "
            "or it ran and failed without writing output"
        )
    message = (
        f"extension output file not written: {output_path} ({cause}) "
        f"(directory listing of {directory}: {listing})"
        f"{_assistant_text_evidence(assistant_text)}"
    )
    return category, message


def _assistant_text_evidence(assistant_text: str) -> str:
    """Echo what the model said when it wrote no output file, so prose-instead-of-tool-call
    is distinguishable from an extension crash.

    Head and tail both: a refusal shows in the opening, a report emitted as text sits at the end.
    """
    text = assistant_text.strip()
    if not text:
        # Distinct from "not captured": zero assistant text alongside a missing
        # output file means the model produced nothing at all, which points at
        # the provider rather than at the extension.
        return " (model produced no assistant text)"
    budget = _MAX_PRESERVED_PAYLOAD_CHARS
    if len(text) <= budget:
        body = text
    else:
        half = budget // 2
        body = f"{text[:half]}\n[...{len(text) - budget} chars elided...]\n{text[-half:]}"
    return f" (model text instead of tool call, {len(text)} chars: {body})"


def _directory_listing(directory: Path, container_id: str | None) -> list[str] | str:
    """Entry names in `directory`, or a sentence saying it is absent."""
    if container_id:
        result = exec_in_sandbox(container_id, ["ls", "-1", str(directory)])
        return sorted(result.stdout.split()) if result.returncode == 0 else "directory does not exist"
    if not directory.exists():
        return "directory does not exist"
    return sorted(entry.name for entry in directory.iterdir())
