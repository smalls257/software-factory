"""The todo-app demo files its issues as written and creates a repo the factory can branch from."""
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "demo_todo_app.py"
spec = importlib.util.spec_from_file_location("demo_todo_app", SCRIPT)
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


def _github(handler):
    return httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(handler))


def test_every_issue_file_has_a_title_line_and_a_body():
    files = sorted(demo.ISSUES_DIR.glob("*.md"))
    assert len(files) >= 3
    for path in files:
        title, _, body = path.read_text().partition("\n")
        assert title.strip() and not title.startswith("#") and "Acceptance" in body, path.name


def test_an_issue_is_filed_with_its_first_line_as_title_and_the_rest_as_body(tmp_path):
    (tmp_path / "01.md").write_text("Add a thing\n\nDo it well.\n")
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(201, json={"number": 4})

    assert demo._file_issue(_github(handler), "o/r", tmp_path / "01.md") == (4, "Add a thing")
    assert sent == [{"title": "Add a thing", "body": "Do it well."}]


def test_the_repo_is_created_with_a_first_commit_and_the_merge_policy_on_main():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path, json.loads(request.content) if request.content else None))
        if request.url.path == "/users/acme":
            return httpx.Response(200, json={"type": "Organization"})
        return httpx.Response(201, json={})

    demo._create_repo(_github(handler), "acme", "todo-app")

    create = next(body for method, path, body in calls if path == "/orgs/acme/repos")
    assert create["auto_init"] is True, "an empty repo has no main for the factory to branch from"
    policy = next(body for method, path, body in calls if path.endswith("/contents/.factory/merge-policy.yaml"))
    assert policy["branch"] == "main"


def test_a_missing_key_stops_with_the_command_that_fixes_it(tmp_path):
    (tmp_path / ".env").write_text("ORCHESTRATOR_API_KEY=a\nCONTEXT_SERVICE_API_KEY=b\nGITHUB_TOKEN=\n")
    with pytest.raises(SystemExit, match="GITHUB_TOKEN.*factory init"):
        demo._read_env(tmp_path / ".env")


class _ScriptedRuns:
    """Answers GET /api/runs/{id} with each scripted status in turn, as the orchestrator would."""

    def __init__(self, statuses):
        self._statuses = list(statuses)

    def get(self, path):
        status = self._statuses.pop(0) if len(self._statuses) > 1 else self._statuses[0]
        return httpx.Response(200, json={"status": status, "prUrl": "https://github.com/o/r/pull/6"},
                              request=httpx.Request("GET", f"http://orchestrator{path}"))


def test_a_gate_points_at_the_studio_on_its_configured_port_and_does_not_eat_the_timeout(monkeypatch, capsys):
    monkeypatch.setattr(demo.time, "sleep", lambda _s: None)
    monkeypatch.setattr(demo, "RUN_TIMEOUT_SECONDS", 2 * demo.POLL_SECONDS)
    runs = _ScriptedRuns(["Running"] + ["WaitingGate"] * 50 + ["Completed"])

    run = demo._wait_for_run(runs, "r1", demo._studio_url({"FACTORY_UI_PORT": "3100"}))

    assert run["status"] == "Completed"
    out = capsys.readouterr().out
    assert "http://localhost:3100" in out and out.count("waiting for your approval") == 1


def test_the_studio_url_defaults_to_port_3000():
    assert demo._studio_url({}) == "http://localhost:3000"
