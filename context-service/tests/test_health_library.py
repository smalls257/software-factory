import json

from starlette.requests import Request

from src.library_boot import LibraryStatus
from src.routers import health
from src.starter_kit import KitSyncReport


class _State:
    pass


class _App:
    state = _State()


def _request(status: LibraryStatus | None) -> Request:
    app = _App()
    app.state = _State()
    if status is not None:
        app.state.library_status = status
    return Request({"type": "http", "app": app})


def _status(overall: str, actions: dict[str, str]) -> LibraryStatus:
    return LibraryStatus(overall, actions, KitSyncReport(status="ok"))


async def _get(status):
    response = await health.library_status(_request(status))
    return response.status_code, json.loads(response.body)


async def test_ok_is_200():
    code, body = await _get(_status("ok", {"open_pull_request": "unchanged"}))
    assert code == 200 and body["status"] == "ok"


async def test_disabled_is_200():
    code, _ = await _get(_status("disabled", {}))
    assert code == 200


async def test_degraded_is_503_and_names_the_conflict():
    code, body = await _get(_status("degraded", {"open_pull_request": "conflict", "commit_and_push": "unchanged"}))
    assert code == 503
    assert body["conflicts"] == ["open_pull_request"]
    assert body["actions"]["open_pull_request"] == "conflict"


async def test_before_boot_finishes_is_503_pending():
    code, body = await _get(None)
    assert code == 503 and body["status"] == "pending"
