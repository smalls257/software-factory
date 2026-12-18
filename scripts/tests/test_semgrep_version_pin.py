"""Every semgrep gate runs the one version pinned in .semgrep/VERSION.

The pre-commit hook and the MSBuild gate used whatever `semgrep` was first on
PATH (Homebrew 1.157 on the dev box), CI installed an unpinned `semgrep>=1.50`,
and the factory venv had 1.171 -- so a rule could pass locally and fail in CI,
or the reverse, with nothing saying which version produced which verdict.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import tomllib
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_VERSION_FILE = _REPO / ".semgrep" / "VERSION"
_LAUNCHER = _REPO / "scripts" / "semgrep-pinned.sh"
_PINNED_INSTALL = 'pip install "semgrep==$(cat .semgrep/VERSION)"'


def _pinned_version() -> str:
    return _VERSION_FILE.read_text().strip()


def test_the_pin_is_one_exact_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", _pinned_version())


def test_every_ci_semgrep_install_uses_the_pin():
    install_lines = []
    for workflow in (_REPO / ".github" / "workflows").glob("*.yml"):
        install_lines += [line.strip() for line in workflow.read_text().splitlines()
                          if re.search(r"pip install .*semgrep", line)]
    assert install_lines, "no CI job installs semgrep"
    assert [line for line in install_lines if _PINNED_INSTALL not in line] == []


def test_the_sdk_dev_extra_pins_the_same_version():
    with open(_REPO / "sdk" / "pyproject.toml", "rb") as handle:
        dev = tomllib.load(handle)["project"]["optional-dependencies"]["dev"]
    assert f"semgrep=={_pinned_version()}" in dev


def test_hook_and_build_gate_run_semgrep_only_through_the_launcher():
    for gate in (_REPO / "scripts" / "hooks" / "pre-commit", _REPO / "orchestrator" / "Directory.Build.targets"):
        text = gate.read_text()
        assert "semgrep-pinned.sh" in text, gate
        bare = [line for line in text.splitlines()
                if re.search(r"(^|[\s\"';])semgrep scan", line) and "semgrep-pinned.sh" not in line]
        assert bare == [], f"{gate.name} runs an unpinned semgrep: {bare}"


def _fake_semgrep(tmp_path: Path, version: str, name: str = "semgrep", version_exit: int = 0) -> Path:
    directory = tmp_path / name
    directory.mkdir()
    fake = directory / "semgrep"
    fake.write_text(f'#!/usr/bin/env bash\nif [ "$1" = "--version" ]; then echo "{version}"; exit {version_exit}; '
                    f'else echo "ran {name}: $*"; fi\n')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    return fake


def _launch(*fakes: Path, args: tuple[str, ...] = ("scan", "--config", "x")) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(_LAUNCHER), *args], cwd=_REPO, capture_output=True, text=True,
                          env={**os.environ, "SEMGREP_BIN": ":".join(map(str, fakes))}, timeout=60)


def test_launcher_refuses_a_mismatched_semgrep_naming_both_versions(tmp_path):
    completed = _launch(_fake_semgrep(tmp_path, "0.0.1"))
    assert completed.returncode != 0
    assert "0.0.1" in completed.stderr and _pinned_version() in completed.stderr
    assert "ran:" not in completed.stdout


def test_launcher_runs_a_matching_semgrep_with_the_arguments(tmp_path):
    completed = _launch(_fake_semgrep(tmp_path, _pinned_version()))
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "ran semgrep: scan --config x"


def test_a_candidate_whose_version_check_fails_is_skipped_for_the_next(tmp_path):
    broken = _fake_semgrep(tmp_path, "garbage", name="broken", version_exit=3)
    good = _fake_semgrep(tmp_path, _pinned_version(), name="good")

    completed = _launch(broken, good)

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "ran good: scan --config x"


def test_only_failing_candidates_fail_loudly_rather_than_silently(tmp_path):
    completed = _launch(_fake_semgrep(tmp_path, "garbage", name="broken", version_exit=3))

    assert completed.returncode == 1
    assert "need semgrep" in completed.stderr and "broken/semgrep=unknown" in completed.stderr


def test_no_candidates_at_all_fails_with_guidance_even_on_bash_3_2():
    """macOS ships bash 3.2, where "${empty[@]}" under set -u aborts with
    'unbound variable' instead of saying what to install."""
    bash = "/bin/bash" if Path("/bin/bash").exists() else "bash"
    completed = subprocess.run([bash, str(_LAUNCHER), "--version"], cwd=_REPO, capture_output=True,
                               text=True, env={**os.environ, "SEMGREP_BIN": "\n"}, timeout=60)

    assert completed.returncode == 1
    assert "unbound variable" not in completed.stderr
    assert "need semgrep" in completed.stderr and "found: none" in completed.stderr
