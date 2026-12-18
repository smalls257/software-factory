"""The shareable export is one parentless commit with no trace of the working branch's authors."""
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "export_shareable_commit.sh"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()


def _repo_with_two_commits(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    for number in (1, 2):
        (tmp_path / "f.txt").write_text(str(number))
        _git(tmp_path, "add", "f.txt")
        _git(tmp_path, "-c", "user.name=Real Person", "-c", "user.email=real@private.test", "commit", "-qm", f"c{number}")
    return tmp_path


def test_the_export_has_no_parent_and_a_neutral_author(tmp_path):
    repo = _repo_with_two_commits(tmp_path)
    sha = subprocess.run([str(SCRIPT), "refs/share/test"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
    assert _git(repo, "rev-parse", "refs/share/test") == sha
    assert _git(repo, "rev-list", "--count", sha) == "1"
    assert _git(repo, "log", "-1", "--format=%an <%ae>|%cn <%ce>", sha) == "Software Factory <noreply@example.invalid>|Software Factory <noreply@example.invalid>"
    assert _git(repo, "rev-parse", f"{sha}^{{tree}}") == _git(repo, "rev-parse", "HEAD^{tree}")


def test_a_ref_outside_refs_share_is_refused(tmp_path):
    repo = _repo_with_two_commits(tmp_path)
    result = subprocess.run([str(SCRIPT), "refs/heads/main"], cwd=repo, capture_output=True, text=True)
    assert result.returncode == 2
