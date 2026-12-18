"""`factory init` and the worker secrets file: created private, never overwritten, path recorded in .env."""
import os
import stat

from test_cli_init import _env, _init, _stub_gh


def _secrets_path(tmp_path):
    return tmp_path / "home" / ".software-factory" / "worker-secrets.env"


def test_init_creates_secrets_file_0600_and_never_overwrites(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)
    _init("--owner", "acme")
    path = _secrets_path(tmp_path)
    assert path.is_file() and stat.S_IMODE(os.stat(path).st_mode) == 0o600

    path.write_text("MODEL_API_KEY=operator-typed\n")
    path.chmod(0o640)
    result = _init("--force")

    assert result.exit_code == 0, result.output
    assert path.read_text() == "MODEL_API_KEY=operator-typed\n"
    assert "operator-typed" not in result.output


def test_init_writes_secrets_file_path_to_root_env(checkout, tmp_path, monkeypatch):
    _stub_gh(tmp_path, monkeypatch)

    _init("--owner", "acme")

    assert _env(checkout / ".env")["FACTORY_SECRETS_FILE"] == str(_secrets_path(tmp_path))


def test_secrets_file_only_leaves_the_env_files_alone(checkout, tmp_path):
    (checkout / ".env").write_text("KEEP=me\n")

    result = _init("--secrets-file-only")

    assert result.exit_code == 0, result.output
    assert (checkout / ".env").read_text() == "KEEP=me\n"
    assert not (checkout / "factory" / ".env").exists()
    assert _secrets_path(tmp_path).is_file()
    assert str(_secrets_path(tmp_path)) in result.output


def test_secrets_file_only_never_overwrites_an_existing_file(checkout, tmp_path):
    path = _secrets_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("MODEL_API_KEY=operator-typed\n")

    result = _init("--secrets-file-only", "--force")

    assert result.exit_code == 0, result.output
    assert path.read_text() == "MODEL_API_KEY=operator-typed\n"
