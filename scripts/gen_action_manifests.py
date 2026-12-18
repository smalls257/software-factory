#!/usr/bin/env python3
"""Generate or verify one JSON manifest per action module.

Context-service cannot import `factory/`, so the manifest is the copy it reads.
`--check` exists so a manifest that drifted from its module fails CI instead
of silently describing an action that no longer exists.
"""

from __future__ import annotations

import argparse
import importlib
import json
import pkgutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO_ROOT), str(REPO_ROOT / "sdk" / "src")]

from factory.action_descriptor import ActionDescriptor, manifest_for, secret_requirements  # noqa: E402

MANIFEST_DIR = REPO_ROOT / "context-service" / "src" / "seed_data" / "actions"
ACTION_PACKAGES = ("factory.nodes", "factory.catalog_nodes")


class VersionNotBumped(Exception):
    pass


class SecretsNotDeclared(Exception):
    """An empty list would seed over an action's real secret requirements without any error."""


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        manifests = _collect_manifests(args.only)
        wanted = {name: _with_history(manifest) for name, manifest in manifests.items()}
    except (VersionNotBumped, SecretsNotDeclared) as exc:
        print(exc)
        return 1
    if args.check:
        return _report_problems(_find_problems(wanted, check_orphans=not args.only))
    _write_all(wanted)
    return 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 on drift")
    parser.add_argument("--only", nargs="+", metavar="NAME", default=[])
    return parser.parse_args(argv)


def _collect_manifests(only: list[str]) -> dict[str, dict]:
    manifests = {}
    for module_name in _action_module_names():
        module = importlib.import_module(module_name)
        action = getattr(module, "ACTION", None)
        if action is not None and (not only or action.name in only):
            assert_secrets_declared(action, getattr(module, "REQUIRED_SECRETS", ()))
            manifests[action.name] = manifest_for(module_name, action)
    return manifests


def assert_secrets_declared(action: ActionDescriptor, module_secrets) -> None:
    if module_secrets and action.required_secrets != secret_requirements(module_secrets):
        raise SecretsNotDeclared(f"{action.name}: ACTION does not declare the module's REQUIRED_SECRETS")


def _action_module_names() -> list[str]:
    names = []
    for package_name in ACTION_PACKAGES:
        package = importlib.import_module(package_name)
        for info in pkgutil.iter_modules(package.__path__):
            if not info.name.startswith("_"):
                names.append(f"{package_name}.{info.name}")
    return names


def _with_history(manifest: dict) -> dict:
    existing = _read_manifest(manifest["name"])
    history = dict(existing.get("history", {}))
    version, digest = str(manifest["version"]), manifest["content_hash"]
    if history.setdefault(version, digest) != digest:
        raise VersionNotBumped(
            f"{manifest['name']}: content changed at version {version}. "
            f"Bump the version of {manifest['name']}."
        )
    return {**manifest, "history": history}


def _read_manifest(name: str) -> dict:
    path = MANIFEST_DIR / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _render(manifest: dict) -> str:
    return json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _write_all(wanted: dict[str, dict]) -> None:
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    for name, manifest in wanted.items():
        (MANIFEST_DIR / f"{name}.json").write_text(_render(manifest), encoding="utf-8")


def _find_problems(wanted: dict[str, dict], *, check_orphans: bool) -> list[str]:
    problems = [p for name, m in wanted.items() if (p := _drift(name, m))]
    if check_orphans:
        on_disk = {path.stem for path in MANIFEST_DIR.glob("*.json")}
        problems += [f"{name}: orphan manifest, no module declares ACTION" for name in sorted(on_disk - wanted.keys())]
    return problems


def _drift(name: str, manifest: dict) -> str | None:
    path = MANIFEST_DIR / f"{name}.json"
    if not path.exists():
        return f"{name}: missing manifest"
    return None if path.read_text(encoding="utf-8") == _render(manifest) else f"{name}: stale manifest"


def _report_problems(problems: list[str]) -> int:
    for problem in problems:
        print(problem)
    if problems:
        print("Run: python scripts/gen_action_manifests.py")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
