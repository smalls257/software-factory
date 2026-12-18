"""Prompt construction for each agent node."""

from __future__ import annotations

from factory.state import FactoryState


def _get(obj, key: str, default=None):
    """Get a value from a dict or Pydantic model uniformly."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def build_coder_prompt(state: FactoryState) -> str:
    """Task description passed to the coder recipe as the `task` param.

    First-pass prompts lead with the original spec. Revision prompts instead
    lead with a kernel that reframes the job as "amend an existing branch
    based on feedback" — the original spec becomes reference material, not
    the primary instruction. This stops the coder from re-executing the
    initial spec and missing what the feedback actually asked for.
    """
    if _is_revision(state):
        return _build_revision_prompt(state)
    return state["task"]


def _is_revision(state: FactoryState) -> bool:
    """Any revision signal means prior work is already committed on the branch."""
    return bool(
        state.get("feedback_reason")
        or state.get("review_findings")
        or state.get("gate_failures")
    )


def _build_revision_prompt(state: FactoryState) -> str:
    parts = [_REVISION_KERNEL, _compose_feedback(state), _original_spec_reference(state)]
    return "\n\n".join(p for p in parts if p)


_REVISION_KERNEL = """\
# Revision pass — existing branch

You are editing a branch that ALREADY has prior work committed from an earlier
pass. This is NOT a new implementation. Before writing any code:

1. Run `git log --oneline -20` and `git diff origin/main...HEAD --stat` to see
   what was built. Read the files the feedback is about before deciding what
   to change.
2. Do NOT recreate files that exist. Do NOT repeat work already done.
3. Address ONLY the feedback below. Do not add unrelated improvements.
4. Consider whether the feedback asks you to REMOVE something. Adding a
   pattern to `.gitignore` does not untrack files that were already
   committed — use `git rm -r --cached <path>` for that. Removing a feature
   means deleting code, not deprecating it. Read the feedback literally.
5. If the feedback contradicts the original spec, the feedback wins — the
   spec is reference only."""


def _compose_feedback(state: FactoryState) -> str:
    """Assemble per-source feedback fragments. Each source owns its framing."""
    fragments = []
    if state.get("feedback_reason"):
        fragments.append(_human_feedback_fragment(state["feedback_reason"]))
    if state.get("review_findings"):
        fragments.append(_reviewer_feedback_fragment(state["review_findings"]))
    if state.get("gate_failures"):
        fragments.append(_build_gate_failure_context(state["gate_failures"]))
    return "\n\n".join(fragments)


def _human_feedback_fragment(reason: str) -> str:
    return f"## Human reviewer feedback\n\nAddress these requests exactly:\n\n{reason}"


def _reviewer_feedback_fragment(findings: list) -> str:
    lines = "\n".join(
        f"- [{_get(f, 'policy_id', '?')}] {_get(f, 'description', '')} "
        f"(confidence: {_get(f, 'confidence', 0):.2f})"
        for f in findings
    )
    return f"## Policy violations from automated review\n\nFix each of these:\n{lines}"


def _original_spec_reference(state: FactoryState) -> str:
    """Keep the spec available as reference, but demote it below the feedback."""
    return f"---\n\n## Original task spec (reference only — prior pass already acted on this)\n\n{state['task']}"


def _build_gate_failure_context(gate_failures: list) -> str:
    """Format the full gate failure history so the coder can see oscillations.

    Passing only the latest failure causes the agent to flip-flop between
    fixes — it resolves error A, introduces error B, then on the next attempt
    resolves B and re-introduces A because it has no memory of what it already
    tried. Surfacing every prior failure lets the agent reason about the
    whole history in one pass.
    """
    lines = [
        "## Quality Gate Failure History",
        "A quality gate runs automatically after each coding attempt.",
        "It checks: restore → build → format → test (in order, stopping at first failure).",
        "Below is every gate failure so far, oldest first. The latest one is what "
        "must be fixed now, but review the earlier ones so you don't re-introduce "
        "errors you previously resolved.",
    ]
    lines.extend(_format_gate_failure(f) for f in gate_failures)
    lines += [
        "\nYou MUST fix the latest failure without regressing the earlier ones.",
        "Do not create new projects or change the solution structure to work around errors.",
    ]
    return "\n".join(lines)


def _format_gate_failure(failure) -> str:
    """Render one gate failure entry as a markdown block."""
    check = _get(failure, "check", "unknown")
    error = (_get(failure, "error", "") or "").strip()
    attempt = _get(failure, "attempt", "?")
    block = [f"\n### attempt {attempt} — failed at `{check}`"]
    if error:
        block += ["```", _strip_dotnet_banner(error)[:2000], "```"]
    return "\n".join(block)


def _strip_dotnet_banner(text: str) -> str:
    """Remove the .NET first-run welcome banner that pollutes error output."""
    import re
    return re.sub(
        r"Welcome to \.NET.*?-{10,}\n",
        "",
        text,
        flags=re.DOTALL,
    ).strip()


def build_test_prompt(state: FactoryState) -> str:
    """Task description passed to the test-writer recipe."""
    return state["task"]


def build_review_prompt(state: FactoryState) -> str:
    """Instructions passed to the reviewer recipe (uses workspace only)."""
    return state["task"]
