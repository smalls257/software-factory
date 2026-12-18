"""The factory-worker image installs exactly what pyproject declares, and that
set covers every third-party module the shipped code imports.

The image used to install from an inline pip list that drifted from
pyproject: paramiko (deploy_ssh_compose / rollback_compose, imported
in-process by the catalog-node activity) and asyncpg (create_tasks via
factory.db) were missing, so those nodes died with ModuleNotFoundError only
when a run reached them.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from importlib.metadata import PackageNotFoundError, distribution, packages_distributions
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

_FACTORY = Path(__file__).resolve().parents[1]
_REPO = _FACTORY.parent
_DOCKERFILE = _FACTORY / "docker" / "Dockerfile.worker"
_IMAGE_REQUIREMENTS_SCRIPT = _FACTORY / "docker" / "image_requirements.py"

# Not shipped as worker/API runtime: test harnesses (pytest, respx, requests
# clients) and the retention job, which has its own image and install line.
_NOT_IMAGE_RUNTIME = {"tests", "characterization", "e2e", "retention", ".venv", "__pycache__"}
_FIRST_PARTY = {"factory", "factory_sdk", "__future__"}


def test_dockerfile_installs_the_derived_requirements_not_an_inline_list():
    install_lines = [line for line in _instructions(_DOCKERFILE) if "pip install" in line]
    assert any("image_requirements.py" in line and "-r " in line for line in install_lines), install_lines
    inline_specs = [line for line in install_lines if any(op in line for op in (">=", "==", "~="))]
    assert inline_specs == [], f"inline requirement specs drift from pyproject: {inline_specs}"


def test_every_runtime_import_is_provided_by_the_image_install_set():
    not_in_test_env, not_in_image = _classify_imports(
        _runtime_third_party_imports(), packages_distributions(),
        _provided_on_every_arch(_image_requirements() + _sdk_requirements()))
    # Checked first: an import this venv cannot map says nothing about the
    # image -- the fix is the test environment (pip install -e "./factory[dev,api]").
    assert not_in_test_env == {}, (
        f"no installed distribution provides these in the TEST venv: {not_in_test_env}")
    assert not_in_image == {}, f"imported by shipped code but not installed in the image: {not_in_image}"


def test_imports_are_classified_by_which_environment_lacks_them():
    imports = {"yaml": {"a.py"}, "mystery": {"b.py"}, "lizard": {"c.py"}}
    module_to_dists = {"yaml": ["PyYAML"], "lizard": ["lizard"]}

    not_in_test_env, not_in_image = _classify_imports(imports, module_to_dists, provided={"pyyaml"})

    assert not_in_test_env == {"mystery": ["b.py"]}
    assert not_in_image == {"lizard": ["c.py"]}


def _classify_imports(imports: dict[str, set[str]], module_to_dists: dict[str, list[str]],
                      provided: set[str]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Split imports into (no distribution installed in this venv, installed here but
    outside the image's install closure)."""
    not_in_test_env: dict[str, list[str]] = {}
    not_in_image: dict[str, list[str]] = {}
    for module, files in imports.items():
        dists = {canonicalize_name(d) for d in module_to_dists.get(module, [])}
        if not dists:
            not_in_test_env[module] = sorted(files)[:3]
        elif not dists & provided:
            not_in_image[module] = sorted(files)[:3]
    return not_in_test_env, not_in_image


def test_dependency_markers_are_evaluated_for_the_image_not_the_host():
    linux_311 = Requirement('only-linux-311; sys_platform == "linux" and python_version < "3.12"')
    darwin = Requirement('only-darwin; sys_platform == "darwin"')
    windows_extra = Requirement('win-cli; platform_system == "Windows" and extra == "cli"')

    for arch in _IMAGE_ARCHES:
        assert _applies_in_image(linux_311, {""}, arch)
        assert not _applies_in_image(darwin, {""}, arch)
        assert not _applies_in_image(windows_extra, {"", "cli"}, arch)


def test_a_distribution_counts_only_if_every_image_arch_installs_it():
    requirements = ["pyyaml", 'lizard; platform_machine == "x86_64"']

    assert "lizard" in _closure(requirements, "x86_64")
    assert "lizard" not in _closure(requirements, "aarch64")
    provided = _provided_on_every_arch(requirements)
    assert "pyyaml" in provided and "lizard" not in provided


def _image_requirements() -> list[str]:
    spec = importlib.util.spec_from_file_location("image_requirements", _IMAGE_REQUIREMENTS_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.image_requirements(_FACTORY / "pyproject.toml")


def _sdk_requirements() -> list[str]:
    # The image also installs sdk/ itself, which brings its own dependencies.
    import tomllib
    with open(_REPO / "sdk" / "pyproject.toml", "rb") as sdk_pyproject:
        return tomllib.load(sdk_pyproject)["project"]["dependencies"]


def _provided_on_every_arch(requirements: list[str]) -> set[str]:
    """Distributions the image installs on every architecture it is built for."""
    return set.intersection(*(_closure(requirements, arch) for arch in _IMAGE_ARCHES))


def _closure(requirements: list[str], arch: str) -> set[str]:
    """Distributions these requirements install on `arch`, transitively."""
    seen: set[str] = set()
    pending = [r for r in map(Requirement, requirements) if _applies_in_image(r, {""}, arch)]
    while pending:
        requirement = pending.pop()
        name = canonicalize_name(requirement.name)
        if name in seen:
            continue
        seen.add(name)
        pending.extend(_dependencies_of(requirement, arch))
    return seen


# Markers are evaluated for the image (python:3.11-slim, built for both
# x86_64 and aarch64), not this host: a darwin-, py3.13- or single-arch
# dependency must not count as installed there, and a distribution counts only
# if every image arch installs it. Which dependencies a package declares still
# comes from the versions installed in THIS venv, so a version skew between
# the venv and the image's resolution can differ; this checks the import
# closure, not versions.
_IMAGE_ARCHES = ("x86_64", "aarch64")
_IMAGE_MARKER_ENVIRONMENT = {
    "sys_platform": "linux", "platform_system": "Linux", "os_name": "posix",
    "python_version": "3.11", "python_full_version": "3.11.0",
    "implementation_name": "cpython", "platform_python_implementation": "CPython",
}


def _dependencies_of(requirement: Requirement, arch: str) -> list[Requirement]:
    try:
        declared = distribution(requirement.name).requires or []
    except PackageNotFoundError:
        return []  # surfaces as a missing module if anything imports it
    extras = set(requirement.extras) | {""}
    return [dep for dep in map(Requirement, declared) if _applies_in_image(dep, extras, arch)]


def _applies_in_image(dependency: Requirement, extras: set[str], arch: str) -> bool:
    if dependency.marker is None:
        return True
    environment = {**_IMAGE_MARKER_ENVIRONMENT, "platform_machine": arch}
    return any(dependency.marker.evaluate({**environment, "extra": extra}) for extra in extras)


def _runtime_third_party_imports() -> dict[str, set[str]]:
    imports: dict[str, set[str]] = {}
    for source in _FACTORY.rglob("*.py"):
        relative = source.relative_to(_FACTORY)
        if _NOT_IMAGE_RUNTIME & set(relative.parts) or source.name == "conftest.py":
            continue
        for module in _top_level_imports(ast.parse(source.read_text())):
            if module not in sys.stdlib_module_names and module not in _FIRST_PARTY:
                imports.setdefault(module, set()).add(str(relative))
    return imports


def _top_level_imports(tree: ast.AST) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module.split(".")[0])
    return modules


def _instructions(dockerfile: Path) -> list[str]:
    """Dockerfile instructions with backslash continuations joined."""
    return dockerfile.read_text().replace("\\\n", " ").splitlines()
