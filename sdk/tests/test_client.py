import json

import httpx
import pytest

from factory_sdk.client import (
    LoopRef,
    RunHandle,
    SubmissionRejected,
    parse_loop_ref,
    submit_loop_run,
)
from factory_sdk.result import Err, Ok


def test_a_name_at_version_parses_into_its_parts():
    assert parse_loop_ref("tracer@3") == Ok(LoopRef("tracer", "3"))


@pytest.mark.parametrize("text", ["tracer", "@3", "tracer@", "a@b@c", "tra cer@1", ""])
def test_a_malformed_loop_ref_is_an_err_naming_the_input(text):
    result = parse_loop_ref(text)

    assert isinstance(result, Err)
    assert repr(text) in result.error


def _submit(handler, project="proj"):
    return submit_loop_run(
        LoopRef("tracer", "3"),
        repo="acme/widgets",
        description="Add health endpoint",
        project=project,
        params={"stack": "dotnet"},
        factory_url="http://orch/",
        transport=httpx.MockTransport(handler),
    )


def test_submit_posts_the_pinned_loop_ref_and_params_as_a_task():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(path=request.url.path, key=request.headers["X-Api-Key"],
                    body=json.loads(request.content))
        return httpx.Response(201, json={"id": "task-1", "runs": [{"id": "run-1"}]})

    result = _submit(handler)

    assert result == Ok(RunHandle(task_id="task-1", run_id="run-1"))
    assert seen["path"] == "/api/tasks"
    assert seen["key"] == "test-key"
    assert seen["body"] == {
        "repo": "acme/widgets", "description": "Add health endpoint",
        "loopRef": "tracer@3", "loopParams": {"stack": "dotnet"}, "project": "proj",
    }


def test_submit_omits_project_when_none_was_given():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "task-1"})

    result = _submit(handler, project=None)

    assert "project" not in seen["body"]
    assert result == Ok(RunHandle(task_id="task-1", run_id=None))


def test_a_rejected_submission_is_an_err_carrying_the_server_detail():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "loop tracer@3 is not published"})

    result = _submit(handler)

    assert result == Err(SubmissionRejected(404, "loop tracer@3 is not published"))


def test_submit_omits_blank_project_string():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "task-1"})

    result = _submit(handler, project="   ")

    assert "project" not in seen["body"]
    assert result == Ok(RunHandle(task_id="task-1", run_id=None))
