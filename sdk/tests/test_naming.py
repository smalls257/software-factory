"""Table-driven checks for the naming rules N1-N8."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory_sdk import naming

RETIRED_FILE = Path(__file__).resolve().parents[2] / "scripts" / "gates" / "retired_names.txt"

NEW_ACTIONS = [
    "open_pull_request", "commit_and_push", "score_pull_request_risk", "merge_pull_request",
    "wait_for_approval", "publish_failed_work", "check_code_quality", "check_dotnet", "check_python",
    "check_typescript", "check_go", "ask_for_help", "open_issue", "check_health_url",
    "start_github_workflow", "wait_for_github_workflow", "run_agents", "deploy_over_ssh",
    "rollback_over_ssh", "deploy_to_local_docker", "rollback_local_docker", "build_docker_image",
    "confirm_stack", "request_rework", "check_react", "check_vue",
]
NEW_LOOPS = [
    "build_feature", "review_pull_request", "triage_ticket", "watch_health", "run_github_deploy",
    "deliver_feature", "deploy_to_local_docker_with_rollback", "deploy_over_ssh_with_rollback",
    "fix_failing_checks",
]
AGENTS = ["coder", "test_writer", "reviewer", "python_coder", "typescript_coder", "react_coder",
          "vue_coder", "python_test_writer", "typescript_test_writer"]


def _rules(problems: list[naming.NamingProblem]) -> set[str]:
    return {p.rule for p in problems}


@pytest.mark.parametrize("kind,names", [("action", NEW_ACTIONS), ("loop", NEW_LOOPS), ("agent", AGENTS)])
def test_planned_names_pass(kind: str, names: list[str]) -> None:
    failures = {n: naming.check_name(kind, n) for n in names if naming.check_name(kind, n)}
    assert failures == {}


@pytest.mark.parametrize("kind,name,expected", [
    ("action", "pw_test_node_1784412345", {"N2", "N3"}),
    ("action", "uat_ui_node_17", {"N2"}),
    ("action", "http_health_probe_test99", {"N3"}),
    ("agent", "pw-swarm-agent", {"N1", "N2"}),
    ("action", "run_test", {"N3"}),
    ("action", "pr", {"N4"}),
    ("action", "handle_issue", {"N2"}),
    ("skill", "Bad_Skill", {"N1"}),
    ("prompt", "good-prompt", set()),
])
def test_bad_names_fail_the_right_rules(kind: str, name: str, expected: set[str]) -> None:
    assert _rules(naming.check_name(kind, name)) == expected


@pytest.mark.parametrize("name", ["test_user_journey", "python_test_writer", "start_test_environment"])
def test_word_test_is_allowed_inside_a_name(name: str) -> None:
    assert naming.check_name("action", name) == []


@pytest.mark.parametrize("name,writes,ok", [
    ("check_python", ["artifact_ref"], False),
    ("check_python", ["check_outcome"], True),
    ("open_issue", ["check_outcome"], False),
    ("open_issue", [], True),
])
def test_check_prefix_travels_with_check_outcome(name: str, writes: list[str], ok: bool) -> None:
    assert (naming.check_check_prefix(name, writes) == []) is ok


@pytest.mark.parametrize("title,ok", [
    ("Open pull request", True), ("open pull request", False), ("Open_pull_request", False),
    ("Ab", False), ("A" * 41, False), (None, False),
])
def test_titles(title: str | None, ok: bool) -> None:
    assert (naming.check_title("action", "x_y", title) == []) is ok


@pytest.mark.parametrize("description,ok", [
    ("Opens a pull request. Use when a branch is pushed. Do not use to merge.", True),
    ("Opens a pull request. Use when a branch is pushed and ready for review.", False),
    ("Use when x. Do not use y.", False),
    (None, False),
])
def test_descriptions(description: str | None, ok: bool) -> None:
    assert (naming.check_description("action", "x_y", description) == []) is ok


def test_retired_names_are_rejected_and_file_parses() -> None:
    retired = naming.parse_retired_names(RETIRED_FILE.read_text(encoding="utf-8"))
    assert _rules(naming.check_not_retired("action", "pr", retired)) == {"N8"}
    assert naming.check_not_retired("loop", "pr", retired) == []
    assert ("loop", "standard-sdlc") in retired and ("agent", "uat-repo-scout") in retired
    assert len({n for k, n in retired if k == "action"}) == 31


def test_new_names_are_not_retired() -> None:
    retired = naming.parse_retired_names(RETIRED_FILE.read_text(encoding="utf-8"))
    clashes = [n for n in NEW_ACTIONS if ("action", n) in retired]
    clashes += [n for n in NEW_LOOPS if ("loop", n) in retired]
    assert clashes == []


def test_parse_ignores_comments_and_blank_lines() -> None:
    assert naming.parse_retired_names("# c\n\naction pr  # why\nloop x\n") == {("action", "pr"), ("loop", "x")}


@pytest.mark.parametrize("line", ["action", "actoin pr", "action pr extra"])
def test_malformed_retired_line_raises_instead_of_being_skipped(line):
    with pytest.raises(ValueError, match="retired names"):
        naming.parse_retired_names(line)
