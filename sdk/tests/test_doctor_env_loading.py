from pathlib import Path

from click.testing import CliRunner

from factory_sdk.cli import main


def test_doctor_loads_root_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("GITHUB_TOKEN=ghp_realtoken1234567890abcdef\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    runner = CliRunner()
    result = runner.invoke(main, ["doctor"])

    # GITHUB_TOKEN came only from the .env file, never from the shell env —
    # if doctor still reports it missing, the load step didn't run.
    assert "GITHUB_TOKEN: missing" not in result.output


def test_dev_loads_root_env_file_before_its_doctor_step(tmp_path, monkeypatch):
    from unittest.mock import patch
    import os

    (tmp_path / ".env").write_text("FACTORY_UI_PORT=3100\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FACTORY_UI_PORT", raising=False)
    seen = {}

    def fake_cmd_dev():
        seen["port"] = os.environ.get("FACTORY_UI_PORT")
        return 0

    with patch("factory_sdk.cli.cmd_dev", side_effect=fake_cmd_dev):
        CliRunner().invoke(main, ["dev"])

    assert seen["port"] == "3100", "factory dev ran without the .env that factory doctor reads"
    monkeypatch.delenv("FACTORY_UI_PORT", raising=False)


def test_dev_does_not_export_the_worker_env_file_into_compose(tmp_path, monkeypatch):
    """factory/.env is the worker's container env; exported, its App key path became a compose mount."""
    from unittest.mock import patch
    import os

    (tmp_path / "factory").mkdir()
    (tmp_path / "factory" / ".env").write_text("GITHUB_APP_PRIVATE_KEY_PATH=~/.ssh/app.pem\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_APP_PRIVATE_KEY_PATH", raising=False)
    seen = {}

    def fake_cmd_dev():
        seen["key_path"] = os.environ.get("GITHUB_APP_PRIVATE_KEY_PATH")
        return 0

    with patch("factory_sdk.cli.cmd_dev", side_effect=fake_cmd_dev):
        CliRunner().invoke(main, ["dev"])

    assert seen["key_path"] is None
