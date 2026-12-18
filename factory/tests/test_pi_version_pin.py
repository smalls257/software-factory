"""Guards against pi-coding-agent version drift between production sandbox
images and whatever `pi` a developer or CI runner has on PATH (tracker #27).

Root cause: 01d5d68a pinned the sandbox Dockerfiles to 0.57.1 to dodge a
0.66.1+ custom-provider auth regression, but left factory/docker/Dockerfile.worker
installing pi unpinned in that same commit. Every skip-reason message on the
integration tests then told developers to `npm i -g @mariozechner/pi-coding-agent`
with no version — so a green integration run could be exercising whatever npm
resolved as "latest" (0.67.68 observed) while production sandboxes stayed on
0.57.1. Ten minor versions apart, with version-sensitive pi behavior in play
(RPC event shapes, set_model, --provider/--model flags), that gap was
invisible to CI by construction.

factory/docker/PI_VERSION is now the single source of truth: every Dockerfile
that installs pi reads it (see the COPY .../PI_VERSION lines), and this test
enforces that no Dockerfile reintroduces a hardcoded literal, plus checks the
`pi` binary actually on PATH (when present) against the same pin.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PIN_FILE = _REPO_ROOT / "factory" / "docker" / "PI_VERSION"

def _dockerfiles_installing_pi() -> tuple[str, ...]:
    """Every Dockerfile under factory/docker/ that installs
    @mariozechner/pi-coding-agent, discovered by content rather than a
    hand-maintained list. A hand-maintained tuple only checks the files
    someone remembered to add to it — a new sandbox Dockerfile that installs
    pi but isn't listed would be silently unchecked, which is exactly the
    drift this test exists to catch (tracker #27)."""
    docker_dir = _REPO_ROOT / "factory" / "docker"
    matches = [
        path for path in sorted(docker_dir.glob("Dockerfile*"))
        if "pi-coding-agent" in path.read_text()
    ]
    return tuple(str(path.relative_to(_REPO_ROOT)) for path in matches)


_DOCKERFILES_INSTALLING_PI = _dockerfiles_installing_pi()

_NPM_INSTALL_PACKAGE_RE = re.compile(r"npm install -g (\S+)@\$\(cat")


def _pi_package_scope_from_dockerfile(dockerfile_path: str) -> str:
    """The npm package name (e.g. @mariozechner/pi-coding-agent) a Dockerfile
    installs, independent of the pinned version. Tracker #123: a migration
    changed the scope on two of five install sites and the build broke on a
    version string from the wrong package — the version pin alone can't catch
    that, only a same-package-name check can."""
    text = (_REPO_ROOT / dockerfile_path).read_text()
    match = _NPM_INSTALL_PACKAGE_RE.search(text)
    assert match, (
        f"{dockerfile_path} installs pi-coding-agent but not via the "
        f"expected `npm install -g <package>@$(cat ...)` form; the "
        f"scope-consistency check doesn't know how to parse it."
    )
    return match.group(1)


_PI_TS_IMPORT_RE = re.compile(r'from "(@[\w.-]+/pi-coding-agent)"')


def _ts_files_importing_pi() -> tuple[str, ...]:
    """Every .ts file under factory/extensions/src that imports types from
    pi-coding-agent, discovered by content — same rationale as
    _dockerfiles_installing_pi: a hand-maintained list only checks the files
    someone remembered to add."""
    src_dir = _REPO_ROOT / "factory" / "extensions" / "src"
    matches = [
        path for path in sorted(src_dir.rglob("*.ts"))
        if "pi-coding-agent" in path.read_text()
    ]
    return tuple(str(path.relative_to(_REPO_ROOT)) for path in matches)


_TS_FILES_IMPORTING_PI = _ts_files_importing_pi()


def _pi_package_scope_from_ts_import(ts_path: str) -> str | None:
    """The npm package scope a .ts file imports types from, or None if the
    file only mentions pi-coding-agent in a comment (no `from "..."` import
    to parse)."""
    text = (_REPO_ROOT / ts_path).read_text()
    match = _PI_TS_IMPORT_RE.search(text)
    return match.group(1) if match else None


def _canonical_version() -> str:
    return _PIN_FILE.read_text().strip()


def test_pi_version_pin_file_has_a_single_version():
    version = _canonical_version()
    assert version, f"{_PIN_FILE} must contain exactly one pi-coding-agent version"
    assert "\n" not in version.strip("\n"), f"{_PIN_FILE} must contain a single version, not multiple lines"


@pytest.mark.parametrize("dockerfile_path", _DOCKERFILES_INSTALLING_PI)
def test_dockerfile_reads_pi_version_from_canonical_pin(dockerfile_path):
    """No Dockerfile may hardcode a `pi-coding-agent@<version>` literal — that
    duplication is exactly how production (0.57.1) and the integration tests
    (0.67.68) drifted apart. Every install must read factory/docker/PI_VERSION."""
    text = (_REPO_ROOT / dockerfile_path).read_text()
    assert "PI_VERSION" in text, (
        f"{dockerfile_path} does not reference the canonical pi version pin "
        f"({_PIN_FILE}); it must COPY and read PI_VERSION instead of "
        f"hardcoding a pi-coding-agent version."
    )
    assert "pi-coding-agent@0." not in text, (
        f"{dockerfile_path} hardcodes a pi-coding-agent version literal. "
        f"Install from $(cat .../PI_VERSION) instead so it cannot drift from "
        f"the canonical pin."
    )


def test_dockerfiles_agree_on_pi_package_scope():
    """The version pin alone doesn't stop scope drift: tracker #123 changed
    the npm package name (not just the version) on two of the five Dockerfiles
    that install pi-coding-agent, and the build failed with a version string
    resolved against the wrong package. Every install site must name the
    identical npm scope — not just read the same version file."""
    scopes_by_dockerfile = {
        path: _pi_package_scope_from_dockerfile(path)
        for path in _DOCKERFILES_INSTALLING_PI
    }
    unique_scopes = set(scopes_by_dockerfile.values())
    assert len(unique_scopes) == 1, (
        f"Dockerfiles disagree on the pi-coding-agent npm package scope: "
        f"{scopes_by_dockerfile}. Every install site must name the same "
        f"package."
    )


def test_dockerfile_and_typescript_imports_agree_on_pi_package_scope():
    """The TypeScript extensions import types from the same package
    (factory/extensions/src/{coder,reviewer,test_writer}.ts,
    common/bounded_bash.ts, test_writer.test.ts). A runtime/types scope split
    — Dockerfiles installing one package, .ts files importing types from
    another — is the same class of drift as tracker #123, just across the
    npm-install/type-import boundary instead of between Dockerfiles."""
    scopes_by_source = {
        path: _pi_package_scope_from_dockerfile(path)
        for path in _DOCKERFILES_INSTALLING_PI
    }
    for path in _TS_FILES_IMPORTING_PI:
        scope = _pi_package_scope_from_ts_import(path)
        if scope is not None:
            scopes_by_source[path] = scope

    unique_scopes = set(scopes_by_source.values())
    assert len(unique_scopes) == 1, (
        f"Dockerfile installs and TypeScript type imports disagree on the "
        f"pi-coding-agent npm package scope: {scopes_by_source}. Runtime "
        f"installs and type imports must name the same package."
    )


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("pi") is None, reason="pi not installed on PATH")
def test_installed_pi_matches_production_pin():
    """The pi binary that integration tests actually drive an agent through
    must match the version production sandboxes run, or a green suite
    validates behavior nobody ships (tracker #27)."""
    completed = subprocess.run(
        ["pi", "--version"], capture_output=True, text=True, timeout=10, check=True
    )
    # pi writes its version to stderr, not stdout — verified empirically;
    # `pi --version` exits 0 with an empty stdout and the version on stderr.
    installed = (completed.stdout or completed.stderr).strip()
    canonical = _canonical_version()
    assert installed == canonical, (
        f"Installed pi version ({installed!r}) does not match the production "
        f"pin in {_PIN_FILE} ({canonical!r}). Integration tests must run "
        f"against the same pi version production sandboxes use — reinstall "
        f"with: npm i -g @mariozechner/pi-coding-agent@{canonical}"
    )
