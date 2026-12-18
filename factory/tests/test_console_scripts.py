"""Every console script the repo declares resolves to a real callable, and
each command name is declared once. factory/pyproject.toml used to declare
`factory = "factory:main"` (never existed) alongside the SDK's working
`factory = "factory_sdk.cli:main"`; which one a venv got depended on
install order."""

from __future__ import annotations

import importlib
import tomllib
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_PYPROJECTS = [_REPO / "factory" / "pyproject.toml", _REPO / "sdk" / "pyproject.toml"]


def _declared_scripts() -> list[tuple[str, str, Path]]:
    scripts = []
    for pyproject in _PYPROJECTS:
        with open(pyproject, "rb") as handle:
            declared = tomllib.load(handle)["project"].get("scripts", {})
        scripts += [(name, target, pyproject) for name, target in declared.items()]
    return scripts


def test_every_declared_console_script_resolves_to_a_callable():
    unresolved = []
    for name, target, pyproject in _declared_scripts():
        module_name, _, attribute = target.partition(":")
        entry = getattr(importlib.import_module(module_name), attribute, None)
        if not callable(entry):
            unresolved.append(f"{name} = {target} ({pyproject.relative_to(_REPO)})")
    assert unresolved == []


def test_each_command_name_is_declared_once():
    names = [name for name, _, _ in _declared_scripts()]
    assert sorted(names) == sorted(set(names)), names


def test_the_documented_factory_command_is_the_sdk_cli():
    targets = {name: target for name, target, _ in _declared_scripts()}
    assert targets["factory"] == "factory_sdk.cli:main"
