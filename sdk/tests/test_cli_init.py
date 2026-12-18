"""`factory init`: a fresh clone gets working env files without hand editing."""
import os
import stat
from pathlib import Path

import pytest
from click.testing import CliRunner

import factory_sdk.cli as cli

REPO_ROOT = Path(__file__).resolve().parents[2]
TOKEN = "gho_stubbed_token_value_123"


def _stub_gh(tmp_path, monkeypatch, token=TOKEN, logged_in=True):
    """A real executable named gh, first on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    body = f"echo {token}" if logged_in else "echo 'not logged in' >&2; exit 1"
    gh.write_text(f"#!/bin/sh\n{body}\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")


def _no_gh(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")


def _env(path: Path) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in path.read_text().splitlines()
             if line and not line.startswith("#") and "=" in line)
    return {key: value for key, value in pairs}


def _init(*args):
    return CliRunner().invoke(cli.main, ["init", *args])


def test_it_fills_every_path_and_secret(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)

    result = _init("--owner", "acme")

    assert result.exit_code == 0, result.output
    env = _env(checkout / ".env")
    home = tmp_path / "home"
    assert env["HOST_FACTORY_DIR"] == str(checkout / "factory")
    assert env["HOST_HOME"] == str(home)
    assert env["HOST_FACTORY_TMP"] == str(home / ".software-factory" / "tmp")
    assert (home / ".software-factory" / "tmp").is_dir()
    assert env["HOST_PYTHON_EXECUTABLE"] == str(checkout / ".venv" / "bin" / "python")
    assert env["GITHUB_OWNER"] == "acme"
    assert env["GITHUB_AUTH_MODE"] == "pat"
    for key in ("ORCHESTRATOR_API_KEY", "CONTEXT_SERVICE_API_KEY", "GITHUB_WEBHOOK_SECRET",
                "JIRA_WEBHOOK_SECRET", "FACTORY_WEBHOOK_SECRET", "HOST_CLI_BRIDGE_TOKEN"):
        assert len(env[key]) >= 43 and env[key] not in ("set-me", "replace-with-strong-random-string")
    assert env["JIRA_ENABLED"] == "false"


def test_it_keeps_the_template_comments_and_order(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)
    template = (checkout / ".env.example").read_text().splitlines()

    _init("--owner", "acme")

    written = (checkout / ".env").read_text().splitlines()
    assert [line for line in written if line.startswith("#")] == [l for l in template if l.startswith("#")]
    assert [l.split("=")[0] for l in written if "=" in l and not l.startswith("#")] == \
           [l.split("=")[0] for l in template if "=" in l and not l.startswith("#")]


def test_the_worker_env_shares_the_orchestrator_key_and_github_token(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)

    _init("--owner", "acme")

    root_env, worker_env = _env(checkout / ".env"), _env(checkout / "factory" / ".env")
    assert worker_env["ORCHESTRATOR_API_KEY"] == root_env["ORCHESTRATOR_API_KEY"]
    assert worker_env["GITHUB_TOKEN"] == TOKEN
    assert worker_env["GITHUB_AUTH_MODE"] == "pat"


def test_the_worker_env_carries_no_github_app_placeholders_in_token_mode(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)

    _init("--owner", "acme")

    worker_env = _env(checkout / "factory" / ".env")
    app_settings = {k: v for k, v in worker_env.items() if "GITHUB_APP_" in k}
    assert app_settings and all(v == "" for v in app_settings.values()), app_settings


def test_both_files_are_private(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)

    _init()

    for path in (checkout / ".env", checkout / "factory" / ".env"):
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_it_refuses_an_existing_env_without_force(checkout):
    (checkout / ".env").write_text("KEEP=me\n")

    result = _init("--owner", "acme")

    assert result.exit_code == 1
    assert "--force" in result.output
    assert (checkout / ".env").read_text() == "KEEP=me\n"


def test_force_overwrites_both_files_and_tightens_permissions(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)
    (checkout / ".env").write_text("KEEP=me\n")
    (checkout / ".env").chmod(0o644)

    result = _init("--force")

    assert result.exit_code == 0, result.output
    assert "KEEP" not in (checkout / ".env").read_text()
    assert stat.S_IMODE(os.stat(checkout / ".env").st_mode) == 0o600


def test_an_existing_worker_env_is_kept_and_flagged(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)
    (checkout / "factory" / ".env").write_text("MINE=1\n")

    result = _init()

    assert (checkout / "factory" / ".env").read_text() == "MINE=1\n"
    assert "kept existing factory/.env" in result.output


def test_the_token_comes_from_gh_and_is_reported_by_key_only(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)

    result = _init("--owner", "acme")

    assert _env(checkout / ".env")["GITHUB_TOKEN"] == TOKEN
    assert "taken from gh: GITHUB_TOKEN" in result.output


def test_an_exported_token_wins_over_gh(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)
    monkeypatch.setenv("GITHUB_TOKEN", "from-shell")

    result = _init()

    assert _env(checkout / ".env")["GITHUB_TOKEN"] == "from-shell"
    assert "detected" in result.output and "taken from gh" not in result.output


@pytest.mark.parametrize("gh_state", ["missing", "logged_out"])
def test_without_a_token_it_stays_blank_and_says_what_to_do(checkout, tmp_path, monkeypatch, gh_state):
    if gh_state == "missing":
        _no_gh(monkeypatch)
    else:
        _stub_gh(tmp_path, monkeypatch, logged_in=False)

    result = _init("--owner", "acme")

    assert result.exit_code == 0
    assert _env(checkout / ".env")["GITHUB_TOKEN"] == ""
    assert "NEEDS A VALUE: GITHUB_TOKEN" in result.output
    assert "gh auth login" in result.output


def test_without_an_owner_it_says_the_placeholder_remains(checkout, tmp_path, monkeypatch):
    _no_gh(monkeypatch)

    result = _init()

    assert "NEEDS A VALUE: GITHUB_OWNER" in result.output
    assert _env(checkout / ".env")["GITHUB_OWNER"] == "your-org-or-user"


def test_it_never_echoes_a_secret_value(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)

    result = _init("--owner", "acme")

    env = {**_env(checkout / ".env"), **_env(checkout / "factory" / ".env")}
    secret_values = [v for k, v in env.items() if k != "FACTORY_SECRETS_FILE"  # a path, not a secret
                     and any(word in k for word in ("KEY", "SECRET", "TOKEN")) and len(v) > 12]
    assert TOKEN in secret_values and len(secret_values) >= 6
    assert not [v for v in secret_values if v in result.output]


def test_the_default_llama_alias_is_a_valid_name_target_pair(checkout, tmp_path, monkeypatch):
    _no_gh(monkeypatch)

    _init()

    name, _, target = _env(checkout / ".env")["LLAMA_HOST_ALIAS"].partition(":")
    assert name and target


@pytest.mark.parametrize("model_host,expected", [
    ("192.168.1.50", "model-host:192.168.1.50"),
    ("gpu-box:192.168.1.50", "gpu-box:192.168.1.50"),
])
def test_model_host_becomes_an_alias_pair(checkout, tmp_path, monkeypatch, model_host, expected):
    _no_gh(monkeypatch)

    _init("--model-host", model_host)

    assert _env(checkout / ".env")["LLAMA_HOST_ALIAS"] == expected


def test_a_half_empty_model_host_is_rejected_before_writing(checkout, monkeypatch):
    _no_gh(monkeypatch)

    result = _init("--model-host", ":10.0.0.1")

    assert result.exit_code == 1
    assert not (checkout / ".env").exists()


def test_outside_a_checkout_it_says_so(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    result = _init()

    assert result.exit_code == 1
    assert "no software-factory checkout" in result.output
