"""Worker secret sources. Violation prevented: Silent Fallback — an unreadable store must never look empty."""
from factory.result import Err, Ok
from factory.secrets.chain import build_worker_secret_source
from factory.secrets.env_source import EnvSecretSource
from factory.secrets.file_sources import load_dotenv_source, load_directory_source


def test_dotenv_file_satisfies_a_lowercase_name(tmp_path):
    path = tmp_path / "secrets.env"
    path.write_text("# comment\nMODEL_API_KEY=x-value\nexport OTHER='quoted'\n")
    source = load_dotenv_source(str(path)).value
    assert source.names() == frozenset({"model_api_key", "other"})
    assert source.read("model_api_key") == Ok("x-value")
    assert source.read("other") == Ok("quoted")


def test_directory_source_strips_trailing_newline(tmp_path):
    (tmp_path / "model_api_key").write_text("dir-value\n")
    source = load_directory_source(str(tmp_path)).value
    assert source.names() == frozenset({"model_api_key"})
    assert source.read("model_api_key") == Ok("dir-value")


def test_env_source_satisfies_name_and_removes_it_from_environ():
    environ = {"FACTORY_SECRET_MODEL_API_KEY": "env-value", "PATH": "/bin"}
    source = EnvSecretSource.take_from(environ)
    assert source.read("model_api_key") == Ok("env-value")
    assert environ == {"PATH": "/bin"}


def test_file_wins_over_env(tmp_path):
    path = tmp_path / "s.env"
    path.write_text("MODEL_API_KEY=from-file\n")
    environ = {"FACTORY_SECRETS_FILE": str(path), "FACTORY_SECRET_MODEL_API_KEY": "from-env"}
    source = build_worker_secret_source(environ).value
    assert source.read("model_api_key") == Ok("from-file")
    assert source.describe() == "file,env"


def test_unreadable_file_is_an_err_naming_the_path(tmp_path):
    missing = str(tmp_path / "nope.env")
    result = build_worker_secret_source({"FACTORY_SECRETS_FILE": missing})
    assert isinstance(result, Err) and missing in result.error


def test_unknown_source_entry_is_an_err():
    result = build_worker_secret_source({"FACTORY_SECRET_SOURCES": "env,vault"})
    assert isinstance(result, Err) and "vault" in result.error


def test_reading_an_unknown_name_names_the_secret_and_source():
    result = EnvSecretSource.take_from({}).read("model_api_key")
    assert isinstance(result, Err) and "model_api_key" in result.error and "env" in result.error


def test_secret_env_values_never_appear_in_the_startup_log(tmp_path, caplog):
    caplog.set_level("INFO")
    build_worker_secret_source({"FACTORY_SECRET_MODEL_API_KEY": "never-logged-value"})
    assert "never-logged-value" not in caplog.text and "1 names from env" in caplog.text


def test_worker_secret_source_fails_loudly_on_a_bad_configuration(monkeypatch):
    import pytest
    from factory.secrets import chain

    monkeypatch.setattr(chain, "_worker_source", None)
    monkeypatch.setenv("FACTORY_SECRET_SOURCES", "vault")
    with pytest.raises(RuntimeError, match="vault"):
        chain.worker_secret_source()
