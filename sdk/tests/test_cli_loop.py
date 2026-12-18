import json

import httpx
from click.testing import CliRunner

import factory_sdk.cli as cli
from factory_sdk.cli import main
from loop_sources import NO_LOOP, VALID_LOOP


def _write(tmp_path, source: str) -> str:
    path = tmp_path / "loop_file.py"
    path.write_text(source)
    return str(path)


def test_preview_prints_the_definition_that_publish_would_send(tmp_path):
    result = CliRunner().invoke(main, ["preview", _write(tmp_path, VALID_LOOP)])

    assert result.exit_code == 0
    assert json.loads(result.output)["name"] == "demo"


def test_preview_of_a_file_without_a_loop_fails_naming_the_problem(tmp_path):
    result = CliRunner().invoke(main, ["preview", _write(tmp_path, NO_LOOP)])

    assert result.exit_code != 0
    assert "No @loop-decorated function" in result.output


def test_publish_reports_the_published_version(tmp_path):
    cli._publish_transport = httpx.MockTransport(
        lambda request: httpx.Response(201, json={"name": "demo", "version": 4, "id": "lv-9"}))

    result = CliRunner().invoke(main, ["publish", _write(tmp_path, VALID_LOOP)])

    assert result.exit_code == 0
    assert "Published: demo@4 (loop_version_id=lv-9)" in result.output


def test_publish_surfaces_a_server_rejection_and_exits_nonzero(tmp_path):
    cli._publish_transport = httpx.MockTransport(
        lambda request: httpx.Response(422, json={"detail": "unknown agent coder@1"}))

    result = CliRunner().invoke(main, ["publish", _write(tmp_path, VALID_LOOP)])

    assert result.exit_code != 0
    assert "unknown agent coder@1" in result.output


def _run_args(*extra: str) -> list[str]:
    return ["run", "tracer@3", "--repo", "acme/widgets", "--task", "Add endpoint", *extra]


def test_run_submits_the_loop_ref_with_its_params_and_stops_on_no_follow():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "task-1", "runs": [{"id": "run-1"}]})

    cli._run_transport = httpx.MockTransport(handler)

    result = CliRunner().invoke(main, _run_args("--param", "stack=dotnet", "--no-follow"))

    assert result.exit_code == 0
    assert "Task created: task-1" in result.output
    assert seen["body"]["loopRef"] == "tracer@3"
    assert seen["body"]["loopParams"] == {"stack": "dotnet"}


def test_run_follows_output_until_the_run_completes(monkeypatch):
    monkeypatch.setattr(cli, "_POLL_SECONDS", 0)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(201, json={"id": "task-1", "runs": [{"id": "run-1"}]})
        return httpx.Response(200, json={"lines": [{"text": "hello\n"}], "status": "completed"})

    cli._run_transport = httpx.MockTransport(handler)

    result = CliRunner().invoke(main, _run_args())

    assert result.exit_code == 0
    assert "hello" in result.output
    assert "Run completed." in result.output


def test_run_exits_nonzero_when_the_run_fails(monkeypatch):
    monkeypatch.setattr(cli, "_POLL_SECONDS", 0)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(201, json={"id": "task-1", "runs": [{"id": "run-1"}]})
        return httpx.Response(200, json={"lines": [], "status": "failed"})

    cli._run_transport = httpx.MockTransport(handler)

    result = CliRunner().invoke(main, _run_args())

    assert result.exit_code == 1


def test_run_gives_up_loudly_after_repeated_output_poll_failures(monkeypatch):
    monkeypatch.setattr(cli, "_POLL_SECONDS", 0)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(201, json={"id": "task-1", "runs": [{"id": "run-1"}]})
        return httpx.Response(500, text="boom")

    cli._run_transport = httpx.MockTransport(handler)

    result = CliRunner().invoke(main, _run_args())

    assert result.exit_code != 0
    assert "Lost connection to orchestrator" in result.output


def _no_request_expected(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"unexpected request to {request.url}")


def test_run_rejects_a_malformed_loop_ref_before_any_request():
    cli._run_transport = httpx.MockTransport(_no_request_expected)

    result = CliRunner().invoke(main, ["run", "tracer", "--repo", "a/b", "--task", "t"])

    assert result.exit_code != 0
    assert "name@version" in result.output


def test_run_rejects_a_param_without_an_equals_sign():
    result = CliRunner().invoke(main, _run_args("--param", "stack"))

    assert result.exit_code != 0
    assert "key=value" in result.output


def test_run_surfaces_a_server_rejection():
    cli._run_transport = httpx.MockTransport(
        lambda request: httpx.Response(404, json={"detail": "loop tracer@3 is not published"}))

    result = CliRunner().invoke(main, _run_args("--no-follow"))

    assert result.exit_code != 0
    assert "loop tracer@3 is not published" in result.output


def test_run_loads_orchestrator_api_key_from_dotenv_and_sends_project_and_params(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("ORCHESTRATOR_API_KEY=dotenv-orch-key\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ORCHESTRATOR_API_KEY", raising=False)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers.get("X-Api-Key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "task-1", "runs": [{"id": "run-1"}]})

    cli._run_transport = httpx.MockTransport(handler)
    result = CliRunner().invoke(
        main,
        _run_args("--project", "alpha", "--param", "stack=python", "--param", "env=staging", "--no-follow"),
    )

    assert result.exit_code == 0
    assert seen["key"] == "dotenv-orch-key"
    assert seen["body"]["project"] == "alpha"
    assert seen["body"]["loopParams"] == {"stack": "python", "env": "staging"}
