"""Supply-chain pins and workflow injection guards (security sweep F-12, F-19).

Violation prevented: Forensic Coding and Silent Fallback in the build chain. A floating tag, a
`curl | bash`, or an action pinned by a movable tag means the next build silently runs code nobody
reviewed; an expression interpolated into a `run:` script lets a dispatch input become shell.
Every check discovers its targets by glob/parse, so a newly added workflow or Dockerfile is
covered without editing this file.
"""
import re
import textwrap
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
REVISION_TEMPLATE_CS = REPO_ROOT / "orchestrator/src/FactoryOrchestrator.Api/Services/RevisionWorkflowTemplate.cs"
SHA_PIN = re.compile(r"@[0-9a-f]{40}(\s|$)")
DIGEST_PIN = re.compile(r"@sha256:[0-9a-f]{64}")


def _workflow_files() -> list[Path]:
    globs = (".github/workflows/*.yml", "templates/github-actions/*.yml",
             "factory/stacks/**/workflows/*.yml", "factory/stacks/_shared/scaffold/deploy.yml.j2")
    return sorted(p for g in globs for p in REPO_ROOT.glob(g))


def _revision_template_yaml() -> str:
    source = REVISION_TEMPLATE_CS.read_text()
    body = re.search(r'Yaml = """\n(.*?)\n\s*""";', source, re.S).group(1)
    return textwrap.dedent(body)


def _workflow_texts() -> dict[str, str]:
    texts = {str(p.relative_to(REPO_ROOT)): p.read_text() for p in _workflow_files()}
    texts["RevisionWorkflowTemplate.cs"] = _revision_template_yaml()
    return texts


def _dockerfiles() -> list[Path]:
    dirs = ("factory/docker", "frontend", "context-service", "orchestrator")
    return sorted(p for d in dirs for p in (REPO_ROOT / d).glob("Dockerfile*"))


def _logical_lines(text: str) -> list[str]:
    return [line.strip() for line in re.sub(r"\\\n", " ", text).splitlines()]


def test_workflow_discovery_is_not_vacuous():
    assert len(_workflow_texts()) >= 6


@pytest.mark.parametrize("name", sorted(_workflow_texts()))
def test_actions_are_pinned_by_commit_sha(name):
    refs = re.findall(r"^\s*-?\s*uses:\s*(\S+.*)$", _workflow_texts()[name], re.M)
    floating = [r for r in refs if not r.startswith("./") and not SHA_PIN.search(r)]
    assert floating == []


@pytest.mark.parametrize("name", sorted(_workflow_texts()))
def test_workflows_declare_top_level_permissions(name):
    assert re.search(r"^permissions:", _workflow_texts()[name], re.M)


def _run_scripts(workflow_yaml: str) -> list[str]:
    document = yaml.safe_load(workflow_yaml)
    steps = [s for job in document["jobs"].values() for s in job.get("steps", [])]
    return [s["run"] for s in steps if "run" in s]


@pytest.mark.parametrize("name", ["RevisionWorkflowTemplate.cs", "templates/github-actions/aws-cicd-gated.yml"])
def test_generated_run_scripts_hold_no_expressions(name):
    scripts_with_expressions = [s for s in _run_scripts(_workflow_texts()[name]) if "${{" in s]
    assert scripts_with_expressions == []


def test_revision_workflow_refuses_fork_pull_requests():
    # A fork PR must never reach the self-hosted runner that holds the webhook secret.
    assert "head.repo.full_name == github.repository" in _revision_template_yaml()


def test_dockerfile_discovery_is_not_vacuous():
    assert len(_dockerfiles()) >= 9


@pytest.mark.parametrize("path", _dockerfiles(), ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_dockerfile_bases_are_pinned_by_digest(path):
    text = path.read_text()
    stages = set(re.findall(r"^FROM\s+\S+\s+AS\s+(\S+)", text, re.M | re.I))
    references = re.findall(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)", text, re.M | re.I)
    # A bare --from name (no tag or registry) is a build stage or a compose additional context.
    references += [r for r in re.findall(r"--from=(\S+)", text) if re.search(r"[:/]", r)]
    external = [r for r in references if r not in stages and r != "scratch"]
    assert [b for b in external if not DIGEST_PIN.search(b)] == []


@pytest.mark.parametrize("path", _dockerfiles(), ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_dockerfiles_never_pipe_downloads_into_a_shell(path):
    piped = [l for l in _logical_lines(path.read_text()) if re.search(r"\|\s*(sudo\s+)?(ba)?sh\b", l)]
    assert piped == []


@pytest.mark.parametrize("path", _dockerfiles(), ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_dockerfile_installs_are_pinned(path):
    lines = _logical_lines(path.read_text())
    assert [l for l in lines if "npm ci ||" in l or "|| npm install" in l] == []
    assert [l for l in lines if _has_unpinned_pip_package(l)] == []


def _has_unpinned_pip_package(line: str) -> bool:
    match = re.search(r"pip3? install\s+(.*?)(?:&&|;|$)", line)
    if not match:
        return False
    tokens = [t.strip("'\"") for t in match.group(1).split()]
    packages = [t for t in tokens if not t.startswith(("-", "$", "/", "."))]
    return any("==" not in p for p in packages if not _is_requirements_path(p))


def _is_requirements_path(token: str) -> bool:
    return token.endswith(".txt")


def test_compose_images_are_pinned_by_digest():
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())
    pulled = [s["image"] for s in compose["services"].values() if "image" in s and "build" not in s]
    assert pulled
    assert [i for i in pulled if not DIGEST_PIN.search(i)] == []


def test_no_csproj_pulls_the_legacy_signalr_1x_package_graph():
    # SignalR ships in the .NET 9 shared framework. The 1.x NuGet package drags in Http.Connections 1.2.0,
    # Newtonsoft.Json 11 and WebUtilities 2.3.0, all carrying advisories (F-18).
    legacy = re.compile(r'Include="Microsoft\.AspNetCore\.SignalR" Version="1\.')
    offenders = [p for p in (REPO_ROOT / "orchestrator").rglob("*.csproj") if legacy.search(p.read_text())]
    assert offenders == []
