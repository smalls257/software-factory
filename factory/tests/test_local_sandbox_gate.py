"""F-15: a run request or loop closure must not be able to pick `local` on its own.

Local mode runs the agent inside the worker with the worker's environment and no egress control, so
untrusted input (an issue prompt-injecting the agent) would reach the orchestrator keys.
"""
from types import SimpleNamespace

import pytest

from factory.cycle_errors import NonRetryableCycleError
from factory.sandbox_mode_selection import ALLOW_LOCAL_SANDBOX_ENV, _resolve_sandbox_mode


def _request(mode, closure=None):
    return SimpleNamespace(SandboxMode=mode, Closure=closure)


def test_a_per_run_local_request_is_refused_by_default(monkeypatch):
    monkeypatch.delenv(ALLOW_LOCAL_SANDBOX_ENV, raising=False)
    with pytest.raises(NonRetryableCycleError, match=ALLOW_LOCAL_SANDBOX_ENV):
        _resolve_sandbox_mode(_request("local"))


def test_a_closure_that_names_local_is_refused_too(monkeypatch):
    monkeypatch.delenv(ALLOW_LOCAL_SANDBOX_ENV, raising=False)
    with pytest.raises(NonRetryableCycleError):
        _resolve_sandbox_mode(_request(None, {"sandbox_mode": "LOCAL"}))


@pytest.mark.parametrize("value", ["", "0", "true", "yes"])
def test_only_an_explicit_one_on_the_worker_opens_local_mode(monkeypatch, value):
    monkeypatch.setenv(ALLOW_LOCAL_SANDBOX_ENV, value)
    with pytest.raises(NonRetryableCycleError):
        _resolve_sandbox_mode(_request("local"))


def test_the_worker_operator_can_allow_local_mode(monkeypatch):
    monkeypatch.setenv(ALLOW_LOCAL_SANDBOX_ENV, "1")
    assert _resolve_sandbox_mode(_request("local")) == "local"


@pytest.mark.parametrize("mode", ["docker", "codespaces", None])
def test_other_modes_need_no_setting(monkeypatch, mode):
    monkeypatch.delenv(ALLOW_LOCAL_SANDBOX_ENV, raising=False)
    assert _resolve_sandbox_mode(_request(mode)) == mode
