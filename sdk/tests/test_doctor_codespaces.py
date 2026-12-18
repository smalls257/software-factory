"""Doctor says whether the token can create Codespaces, and fails only when Codespaces is the default."""
import subprocess

import pytest

from factory_sdk.doctor import ProbeStatus, run_all_probes
from factory_sdk.doctor_codespaces import probe_codespaces_scope
from factory_sdk.doctor_pat import TokenIdentity

TOKEN = {"GITHUB_TOKEN": "ghp_" + "a" * 36}
CODESPACES_DEFAULT = {**TOKEN, "FACTORY_SANDBOX_MODE": "codespaces"}


def _identity(scopes):
    return lambda token: TokenIdentity(status=200, login="octo-dev", scopes=scopes, error="")


def test_a_token_with_the_codespace_scope_passes():
    result = probe_codespaces_scope(TOKEN, _identity("repo, workflow, codespace"))
    assert result.status is ProbeStatus.PASS and "can create Codespaces" in result.detail


def test_a_missing_scope_fails_when_codespaces_is_the_default():
    result = probe_codespaces_scope(CODESPACES_DEFAULT, _identity("repo, workflow"))
    assert result.status is ProbeStatus.FAIL
    assert "codespace" in result.remediation


def test_a_missing_scope_is_reported_but_passes_for_docker_setups():
    result = probe_codespaces_scope(TOKEN, _identity("repo, workflow"))
    assert result.status is ProbeStatus.PASS
    assert "lacks the `codespace` scope" in result.detail


@pytest.mark.parametrize("env, status", [({}, ProbeStatus.PASS), ({"FACTORY_SANDBOX_MODE": "codespaces"}, ProbeStatus.FAIL)])
def test_no_token(env, status):
    assert probe_codespaces_scope(env, _identity("codespace")).status is status


def test_doctor_runs_the_codespaces_probe():
    results = run_all_probes(CODESPACES_DEFAULT, run_cmd=lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
                             dir_exists=lambda p: True, file_exists=lambda p: True,
                             fetch_providers=lambda url: [], check_url=lambda url: True,
                             fetch_registry=lambda url: None, fetch_token_identity=_identity("repo, workflow"))
    codespaces = next(r for r in results if r.name == "codespaces")
    assert codespaces.status is ProbeStatus.FAIL
