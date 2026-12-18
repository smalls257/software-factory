"""Doctor in personal-access-token mode: it asks GitHub whether the token works, not whether Apps exist."""
import httpx
import pytest

from factory_sdk.doctor import ProbeStatus, run_all_probes
from factory_sdk.doctor_pat import TokenIdentity, github_auth_mode, probe_github_pat

CLASSIC = "ghp_" + "a" * 36
FINE_GRAINED = "github_pat_" + "b" * 40


def _identity(status=200, login="octo-dev", scopes="repo, workflow"):
    return lambda token: TokenIdentity(status=status, login=login, scopes=scopes, error="")


@pytest.mark.parametrize("env, mode", [
    ({"GITHUB_AUTH_MODE": "pat"}, "pat"),
    ({"GITHUB_AUTH_MODE": "app", "GITHUB_TOKEN": CLASSIC}, "app"),
    ({"GITHUB_TOKEN": CLASSIC}, "pat"),
    ({"GITHUB_TOKEN": CLASSIC, "GITHUB_APP_ID": "1"}, "app"),
    ({}, "app"),
])
def test_the_auth_mode_follows_the_same_rule_as_the_factory(env, mode):
    assert github_auth_mode(env) == mode


def test_a_classic_token_with_repo_and_workflow_passes_and_names_its_user():
    result = probe_github_pat({"GITHUB_TOKEN": CLASSIC}, fetch_identity=_identity())

    assert result.status is ProbeStatus.PASS
    assert "octo-dev" in result.detail


def test_a_classic_token_missing_workflow_fails_and_says_which_scope():
    result = probe_github_pat({"GITHUB_TOKEN": CLASSIC}, fetch_identity=_identity(scopes="repo"))

    assert result.status is ProbeStatus.FAIL
    assert "workflow" in result.detail
    assert "https://github.com/settings/tokens" in result.remediation


def test_a_rejected_token_fails_with_the_status_github_gave():
    result = probe_github_pat({"GITHUB_TOKEN": CLASSIC}, fetch_identity=_identity(status=401, login="", scopes=None))

    assert result.status is ProbeStatus.FAIL
    assert "401" in result.detail and "expired or revoked" in result.remediation


def test_a_fine_grained_token_cannot_be_checked_so_the_needed_permissions_are_named():
    result = probe_github_pat({"GITHUB_TOKEN": FINE_GRAINED}, fetch_identity=_identity(scopes=None))

    assert result.status is ProbeStatus.PASS
    assert "fine-grained" in result.detail
    for permission in ("Contents", "Pull requests", "Issues", "Workflows"):
        assert permission in result.detail


def test_an_unreachable_github_fails_instead_of_passing_unchecked():
    unreachable = lambda token: TokenIdentity(status=None, login="", scopes=None, error="connection refused")

    result = probe_github_pat({"GITHUB_TOKEN": CLASSIC}, fetch_identity=unreachable)

    assert result.status is ProbeStatus.FAIL and "connection refused" in result.detail


def test_a_missing_token_fails_without_calling_github():
    def never(token):
        raise AssertionError("asked GitHub about a token that is not set")

    result = probe_github_pat({"GITHUB_AUTH_MODE": "pat"}, fetch_identity=never)

    assert result.status is ProbeStatus.FAIL and "GITHUB_TOKEN" in result.remediation


def _doctor(env, **kw):
    from test_doctor import _COMPOSE, _REGISTRY_WITH_BOUND_AGENTS
    return run_all_probes(
        env={"HOST_FACTORY_DIR": "/x", "HOST_PYTHON_EXECUTABLE": "/x/python", "FACTORY_COMPOSE_FILE": _COMPOSE, **env},
        fetch_registry=_REGISTRY_WITH_BOUND_AGENTS,
        run_cmd=lambda *a, **k: type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})(),
        dir_exists=lambda p: True, file_exists=lambda p: True,
        fetch_providers=lambda url: [{"id": "p", "is_default": True, "base_url": "http://x"}],
        check_url=lambda url: True, **kw,
    )


def test_pat_mode_does_not_ask_for_any_github_app_setting():
    results = _doctor({"GITHUB_TOKEN": CLASSIC}, fetch_token_identity=_identity())

    assert all(r.status is ProbeStatus.PASS for r in results)
    assert not any("GITHUB_APP_" in r.detail + r.remediation for r in results)


def test_pat_mode_with_a_bad_token_fails_the_whole_doctor():
    results = _doctor({"GITHUB_TOKEN": CLASSIC}, fetch_token_identity=_identity(status=401, login="", scopes=None))

    assert results[0].name == "GITHUB_TOKEN" and results[0].status is ProbeStatus.FAIL


_APP_ENV = {"GITHUB_AUTH_MODE": "app", "GITHUB_APP_ID": "1", "GITHUB_APP_INSTALLATION_ID": "2", "GITHUB_APP_PRIVATE_KEY_PATH": "/x/key.pem"}


def test_a_dead_token_fails_doctor_even_when_the_env_file_is_not_in_pat_mode():
    # The live defect: .env said app mode, the orchestrator was switched to pat over the API,
    # and doctor reported "GITHUB_TOKEN: set (40 chars)" PASS for a token GitHub rejects.
    results = _doctor({**_APP_ENV, "GITHUB_TOKEN": CLASSIC}, fetch_token_identity=_identity(status=401, login="", scopes=None))

    assert results[0].name == "GITHUB_TOKEN" and results[0].status is ProbeStatus.FAIL
    assert "401" in results[0].detail and "https://github.com/settings/tokens" in results[0].remediation


def test_a_working_token_in_app_mode_still_passes():
    results = _doctor({**_APP_ENV, "GITHUB_TOKEN": CLASSIC}, fetch_token_identity=_identity())

    assert results[0].status is ProbeStatus.PASS


def test_app_mode_without_a_token_does_not_ask_github_about_one():
    def never(token):
        raise AssertionError("asked GitHub about a token that is not set")

    results = _doctor(_APP_ENV, fetch_token_identity=never)

    assert results[0].status is ProbeStatus.PASS and "not set" in results[0].detail
