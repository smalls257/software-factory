"""The fake gh answers the Codespaces verbs the driver uses the way GitHub does, and refuses the rest."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "fake_codespaces_gh.py"
spec = importlib.util.spec_from_file_location("fake_codespaces_gh", SCRIPT)
fake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fake)


def test_a_verb_the_driver_does_not_use_is_refused_not_faked(capsys):
    assert fake.main(["pr", "create"]) == 1
    assert "does not emulate" in capsys.readouterr().err


def test_auth_status_fails_without_a_token(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert fake.main(["auth", "status"]) == 1


def test_create_refuses_a_branch_the_repo_does_not_have_before_starting_anything(monkeypatch, capsys):
    started = []
    monkeypatch.setattr(fake, "_branch_exists", lambda slug, branch: False)
    monkeypatch.setattr(fake, "_docker", lambda *args: started.append(args) or "")

    code = fake.main(["codespace", "create", "-R", "o/r", "-b", "agent/x", "-m", "basicLinux32gb",
                      "--display-name", "factory-run-1"])

    assert code == 1 and started == []
    assert "branch 'agent/x' not found in o/r" in capsys.readouterr().err


def test_create_without_a_branch_uses_the_default_branch_as_gh_does(monkeypatch):
    checked = []
    monkeypatch.setattr(fake, "_default_branch", lambda slug: "main")
    monkeypatch.setattr(fake, "_branch_exists", lambda slug, branch: checked.append(branch) or False)

    fake.main(["codespace", "create", "-R", "o/r", "--display-name", "factory-run-1"])

    assert checked == ["main"]
