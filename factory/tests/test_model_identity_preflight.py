"""Tests for the model-identity preflight (tracker #85).

Tracker #77 proved the model host holds ONE model resident and silently
serves it regardless of the model id requested: a fake, provably nonexistent
model id still comes back HTTP 200, served by whatever model is actually
loaded. `assert_model_identity` is the preflight that catches this BEFORE a
run's first turn — one minimal completion, read the model id the response
body actually names, compare against what was requested.

These tests drive the real fake-model HTTP server (factory/tests/fake_model)
rather than mocking httpx, so the assertion is against real request/response
bytes, not a description of them.
"""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from factory.agents.backends.pi import (
    ModelIdentityAnswerTimeout,
    ModelIdentityMismatch,
    ModelIdentityUnreachable,
    _identities_match,
    assert_model_identity,
)
from factory.tests.fake_model.server import ScriptedResponseServer, text_response


@pytest.fixture
def server():
    s = ScriptedResponseServer()
    s.set_responses([text_response("hi")])
    s.start()
    yield s
    s.stop()


def _env_for(server: ScriptedResponseServer, *, model: str) -> dict:
    return {
        "OPENAI_BASE_URL": server.base_url,
        "OPENAI_API_KEY": "test-key",
        "PI_MODEL": model,
    }


# ── Comparison rule ────────────────────────────────────────────────────────────

def test_identities_match_exact_string():
    assert _identities_match("resident-model", "resident-model")


def test_identities_match_rejects_qualified_form_on_served_side():
    # Tracker #85 tolerated a "namespace/model" qualification here as an
    # unverified guess. Tracker #88 probed the actual local-llama host and
    # found served ids come back exact, never requalified — so this is a
    # genuine mismatch, not a variance to tolerate.
    assert not _identities_match("resident-model", "org/resident-model")


def test_identities_match_rejects_qualified_form_on_requested_side():
    assert not _identities_match("org/resident-model", "resident-model")


def test_identities_match_rejects_genuinely_different_model():
    """The defect this whole ticket exists to catch: a served id that is
    simply a different model, not a qualified form of the requested one."""
    assert not _identities_match("totally-fake-model-xyz", "some-other-resident-model")


def test_identities_match_rejects_different_namespace_same_model_name():
    """Tracker #88: with the tolerance still in place, requested "a/model-x"
    served "b/model-x" would have been ACCEPTED — a strictly weaker guard
    than plain equality. Pins that this now rejects."""
    assert not _identities_match("a/model-x", "b/model-x")


def test_identities_match_rejects_missing_served_id():
    assert not _identities_match("resident-model", None)


# ── assert_model_identity: passes on a genuinely correct match ─────────────────

def test_assert_model_identity_passes_when_served_matches_requested(server):
    server.served_model_id = "resident-model"
    assert_model_identity(_env_for(server, model="resident-model"), log_label="t")  # no raise


# ── assert_model_identity: the literal probe from the ticket ───────────────────

def test_assert_model_identity_rejects_fake_requested_model_id(server):
    """Reproduces the tracker #77 proof directly: request a model id that
    does not exist. The host (here, the fake server) still answers 200,
    served by its one resident model — the guard must reject that."""
    server.served_model_id = "actually-resident-model"

    with pytest.raises(ModelIdentityMismatch) as exc_info:
        assert_model_identity(_env_for(server, model="totally-fake-model-xyz"), log_label="coder attempt 1/2")

    assert exc_info.value.requested == "totally-fake-model-xyz"
    assert exc_info.value.served == "actually-resident-model"
    message = str(exc_info.value)
    assert "totally-fake-model-xyz" in message
    assert "actually-resident-model" in message


# ── assert_model_identity: unreachable is a distinct failure from mismatch ─────

def test_assert_model_identity_raises_unreachable_when_provider_is_down():
    server = ScriptedResponseServer()
    server.start()
    dead_base_url = server.base_url
    server.stop()  # port released — connections are now refused, not accepted-and-ignored

    with pytest.raises(ModelIdentityUnreachable) as exc_info:
        assert_model_identity(
            {"OPENAI_BASE_URL": dead_base_url, "OPENAI_API_KEY": "k", "PI_MODEL": "m"},
            log_label="t",
        )

    assert dead_base_url in str(exc_info.value)


def test_unreachable_is_not_reported_as_a_mismatch():
    """A connectivity failure must never surface through the same exception
    type as a genuine identity mismatch — collapsing them is the "one value
    meaning two things" defect this preflight exists to avoid."""
    server = ScriptedResponseServer()
    server.start()
    dead_base_url = server.base_url
    server.stop()

    try:
        assert_model_identity(
            {"OPENAI_BASE_URL": dead_base_url, "OPENAI_API_KEY": "k", "PI_MODEL": "m"},
            log_label="t",
        )
    except ModelIdentityMismatch:
        pytest.fail("connectivity failure must raise ModelIdentityUnreachable, not ModelIdentityMismatch")
    except ModelIdentityUnreachable:
        pass


# ── assert_model_identity: scoped skips ─────────────────────────────────────────

def test_assert_model_identity_skips_without_base_url():
    with patch("factory.agents.backends._pi_identity.httpx.post", side_effect=AssertionError("must not probe")):
        assert_model_identity({"OPENAI_API_KEY": "k", "PI_MODEL": "m"}, log_label="t")


def test_assert_model_identity_skips_without_model(server):
    with patch("factory.agents.backends._pi_identity.httpx.post", side_effect=AssertionError("must not probe")):
        assert_model_identity({"OPENAI_BASE_URL": server.base_url, "OPENAI_API_KEY": "k"}, log_label="t")


def test_assert_model_identity_skips_without_api_key(server):
    with patch("factory.agents.backends._pi_identity.httpx.post", side_effect=AssertionError("must not probe")):
        assert_model_identity({"OPENAI_BASE_URL": server.base_url, "PI_MODEL": "m"}, log_label="t")


# ── Wired into the run path: the mismatch blocks the run before it starts ──────

def test_execute_pi_rejects_mismatch_before_launching_pi_subprocess(server, tmp_path):
    """The preflight must run before _run_subprocess — a mismatch must never
    let a PI attempt actually start. Stubs _run_subprocess to raise if
    called at all, so any call surfaces as the wrong exception type and
    fails the test distinctly from the expected ModelIdentityMismatch."""
    from factory.agents.backends.pi import run_pi_direct

    server.served_model_id = "actually-resident-model"

    with (
        patch(
            "factory.agents.backends.pi._run_subprocess",
            side_effect=AssertionError("PI subprocess must not launch after an identity mismatch"),
        ),
    ):
        with pytest.raises(ModelIdentityMismatch):
            run_pi_direct(
                system_prompt="sys",
                task_prompt="task",
                workspace=str(tmp_path),
                env=_env_for(server, model="totally-fake-model-xyz"),
                log_label="coder attempt 1/2",
            )


# ── assert_model_identity: a loading provider is not an unreachable one ────────
#
# A swap-router host pages the requested model onto the GPU on first touch.
# Measured against this factory's provider: warm probe 0.09s, cold load 59.8s.
# One scalar timeout made that indistinguishable from a dead host and failed a
# live acceptance run at 15s under the message "could not reach", while the
# provider was up and one hop away.

def test_connect_is_budgeted_short_and_read_long():
    """A dead host must still fail in seconds; a loading one must be waited on."""
    captured = {}

    def capture(*args, **kwargs):
        captured["timeout"] = kwargs["timeout"]
        raise httpx.ReadTimeout("timed out")

    with patch("factory.agents.backends._pi_identity.httpx.post", side_effect=capture):
        with pytest.raises(ModelIdentityAnswerTimeout):
            assert_model_identity(
                {"OPENAI_BASE_URL": "http://provider.test/v1", "OPENAI_API_KEY": "k", "PI_MODEL": "m"},
                log_label="t",
            )

    timeout = captured["timeout"]
    assert isinstance(timeout, httpx.Timeout), "a scalar timeout cannot separate connect from read"
    assert timeout.connect <= 30, "an absent host must fail fast, not sit for the read budget"
    assert timeout.read >= 60, "the read budget must cover a cold model page-in"
    assert timeout.read > timeout.connect


def test_a_silent_provider_is_not_reported_as_unreachable():
    with patch("factory.agents.backends._pi_identity.httpx.post", side_effect=httpx.ReadTimeout("timed out")):
        try:
            assert_model_identity(
                {"OPENAI_BASE_URL": "http://provider.test/v1", "OPENAI_API_KEY": "k", "PI_MODEL": "m"},
                log_label="t",
            )
        except ModelIdentityUnreachable:
            pytest.fail("a provider that connected then went quiet is reachable — it must not read as unreachable")
        except ModelIdentityAnswerTimeout as exc:
            message = str(exc)
            assert "could not reach" not in message, "the message must not blame reachability"
            assert "reachable" in message
            assert "180" in message, "the budget that was exceeded must be legible without reading source"


def test_a_refused_connection_still_reports_unreachable():
    """Guard against over-correcting: a genuinely absent host keeps its own name."""
    with patch("factory.agents.backends._pi_identity.httpx.post", side_effect=httpx.ConnectError("refused")):
        with pytest.raises(ModelIdentityUnreachable):
            assert_model_identity(
                {"OPENAI_BASE_URL": "http://provider.test/v1", "OPENAI_API_KEY": "k", "PI_MODEL": "m"},
                log_label="t",
            )
