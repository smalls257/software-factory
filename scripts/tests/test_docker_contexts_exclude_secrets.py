"""No secret file may reach any Docker image build context (security sweep F-01).

Violation prevented: Infected Core in the image supply chain -- a `COPY factory/`
silently ships `factory/.env` and the GitHub App key into a layer that a sandboxed
agent can read. A re-implementation of Docker's ignore matcher would only prove
that *our* matcher agrees with *our* patterns, so this test hands the real
`docker build` a context and reads back what the daemon actually received.

Method: for every build context named in a compose file (discovered by parsing
the compose files, never hard-coded), make a temp directory holding only that
context's own ignore file, plant fake secrets at several depths, and export what
`COPY . /ctx/` captures. Only the ignore file matters to the match, so the real
context (node_modules, .venv, ...) is never copied.
"""
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPTHS = ("", "a/", "a/b/c/")
SECRET_NAMES = (
    ".env", ".env.local", ".env.production", ".env.bak-1781622087",
    "app.pem", "app.key", "app.p12", "app.pfx",
    "worker-secrets.env", "id_rsa", "id_rsa.pub", "id_ed25519", "id_ed25519.pub", "settings.bak",
)
LEGITIMATE_NAMES = (".env.example", "app.py")
# Local tool config directories: their files are not secrets by name, so they are matched by directory.
PRIVATE_DIRS = (".claude",)


def _compose_files() -> list[Path]:
    tracked = subprocess.run(
        ["git", "ls-files", "docker-compose*.yml", "**/docker-compose*.yml"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()
    return [REPO_ROOT / name for name in tracked]


class _ComposeLoader(yaml.SafeLoader):
    """Compose-only tags (!override, !reset) carry merge intent we do not need here."""


for _tag in ("!override", "!reset"):
    _ComposeLoader.add_multi_constructor(_tag, lambda loader, suffix, node: None)


def _build_sections(compose_file: Path):
    document = yaml.load(compose_file.read_text(), Loader=_ComposeLoader) or {}  # noqa: S506 - SafeLoader subclass
    services = document.get("services") or {}
    for name, service in services.items():
        build = (service or {}).get("build")
        if build:
            yield name, ({"context": build} if isinstance(build, str) else build)


def _local_dir(compose_file: Path, reference: str) -> Path | None:
    """None for non-path contexts (docker-image://, URLs, git remotes)."""
    if "://" in reference or reference.startswith("git@"):
        return None
    return (compose_file.parent / reference).resolve()


def discover_build_contexts() -> dict[tuple[Path, str], list[str]]:
    """Map (context dir, dockerfile name) -> the services that build from it."""
    found: dict[tuple[Path, str], list[str]] = {}
    for compose_file in _compose_files():
        for service, build in _build_sections(compose_file):
            context = _local_dir(compose_file, build.get("context", "."))
            dockerfile = Path(build.get("dockerfile", "Dockerfile")).name
            extras = [_local_dir(compose_file, ref)
                      for ref in (build.get("additional_contexts") or {}).values()]
            label = f"{compose_file.relative_to(REPO_ROOT)}:{service}"
            for path, name in [(context, dockerfile)] + [(e, "Dockerfile") for e in extras]:
                if path is not None:
                    found.setdefault((path, name), []).append(label)
    return found


def _is_private(path: str) -> bool:
    return Path(path).name in SECRET_NAMES or any(part in PRIVATE_DIRS for part in Path(path).parts)


def _plant_files(context_dir: Path) -> None:
    for depth in DEPTHS:
        (context_dir / depth).mkdir(parents=True, exist_ok=True)
        for name in SECRET_NAMES + LEGITIMATE_NAMES:
            (context_dir / depth / name).write_text("FAKE-NOT-A-SECRET\n")
        for private_dir in PRIVATE_DIRS:
            (context_dir / depth / private_dir).mkdir(exist_ok=True)
            (context_dir / depth / private_dir / "settings.local.json").write_text("{}\n")


def _install_ignore_file(real_context: Path, dockerfile_name: str, temp_context: Path) -> None:
    """Mirror BuildKit's lookup: <Dockerfile>.dockerignore beats the root .dockerignore."""
    dockerfile_ignore = _dockerfile_ignore_beside(real_context, dockerfile_name)
    if dockerfile_ignore:
        shutil.copy(dockerfile_ignore, temp_context / f"{dockerfile_name}.dockerignore")
    root_ignore = real_context / ".dockerignore"
    if root_ignore.exists():
        shutil.copy(root_ignore, temp_context / ".dockerignore")


def _dockerfile_ignore_beside(real_context: Path, dockerfile_name: str) -> Path | None:
    for candidate in real_context.rglob(f"{dockerfile_name}.dockerignore"):
        if "node_modules" not in candidate.parts:
            return candidate
    return None


def _files_docker_delivers(temp_context: Path, dockerfile_name: str, export_dir: Path) -> set[str]:
    (temp_context / dockerfile_name).write_text("FROM scratch\nCOPY . /ctx/\n")
    result = subprocess.run(
        ["docker", "build", "--no-cache", "--quiet", "-f", str(temp_context / dockerfile_name),
         "--output", f"type=local,dest={export_dir}", str(temp_context)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, f"docker build failed for {temp_context}:\n{result.stderr}"
    return {str(p.relative_to(export_dir / "ctx")) for p in (export_dir / "ctx").rglob("*") if p.is_file()}


def _delivered_files_for(real_context: Path, dockerfile_name: str, scratch: Path) -> set[str]:
    temp_context = scratch / "context"
    _plant_files(temp_context)
    _install_ignore_file(real_context, dockerfile_name, temp_context)
    return _files_docker_delivers(temp_context, dockerfile_name, scratch / "export")


def _docker_build_available() -> bool:
    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(["docker", "buildx", "version"], capture_output=True)
    return probe.returncode == 0 and subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def test_compose_files_yield_the_known_build_contexts():
    """Guards the discovery itself: an empty map would let the real test pass vacuously."""
    contexts = {path.relative_to(REPO_ROOT).as_posix() or "." for path, _ in discover_build_contexts()}
    assert {".", "factory", "orchestrator", "context-service", "frontend", "docs/user-guide"} <= contexts


@pytest.mark.skipif(not _docker_build_available(), reason="docker CLI/daemon with buildx is unavailable; this test needs a real `docker build`")
def test_no_secret_file_reaches_any_image_build_context(tmp_path):
    leaks, missing = [], []
    for index, ((context, dockerfile), services) in enumerate(sorted(discover_build_contexts().items())):
        scratch = tmp_path / str(index)
        delivered = _delivered_files_for(context, dockerfile, scratch)
        label = f"{context.relative_to(REPO_ROOT).as_posix()} (built by {', '.join(services)})"
        leaks += [f"{label}: LEAKED {path}" for path in sorted(delivered) if _is_private(path)]
        missing += [f"{label}: legitimate file dropped {n}" for n in LEGITIMATE_NAMES
                    if not any(Path(p).name == n for p in delivered)]
    assert not leaks, "secret files reach a build context:\n" + "\n".join(leaks)
    assert not missing, "the ignore file over-excludes (or the build is vacuous):\n" + "\n".join(missing)
