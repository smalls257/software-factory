"""Build the starter kit from its sources, or --check that nothing is stale, unlocked, or unbumped."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kit_build.agents import build_agent  # noqa: E402
from kit_build.locks import LOCKED_KINDS, check_locks, lock_problem, record_lock, serialize  # noqa: E402
from kit_build.loops import build_loop  # noqa: E402
from kit_build.manifest import manifest_bytes, required_actions  # noqa: E402


def build_outputs(kit_dir: Path) -> dict[Path, bytes]:
    """Every generated file the sources imply, by path, without writing anything."""
    outputs: dict[Path, bytes] = {}
    loop_jsons = []
    for source in sorted((kit_dir / "agents-src").glob("*.md")):
        outputs[kit_dir / "agents" / f"{source.stem}.json"] = serialize(build_agent(source, kit_dir / "agents-src"))
    for source in sorted((kit_dir / "loops-src").glob("*.py")):
        loop_jsons.append(build_loop(source))
        outputs[kit_dir / "loops" / f"{source.stem}.json"] = serialize(loop_jsons[-1])
    outputs[kit_dir / "kit.json"] = manifest_bytes(kit_dir, required_actions(loop_jsons))
    return outputs


def locked_items(kit_dir: Path, outputs: dict[Path, bytes]):
    for kind, folder in LOCKED_KINDS.items():
        for path, built in outputs.items():
            if path.parent == kit_dir / folder:
                yield kind, path.stem, json.loads(built)["version"], built


def orphans(kit_dir: Path, outputs: dict[Path, bytes]) -> list[Path]:
    on_disk = [p for folder in LOCKED_KINDS.values() for p in (kit_dir / folder).glob("*.json")]
    return [p for p in on_disk if p not in outputs]


def check(kit_dir: Path) -> list[str]:
    outputs = build_outputs(kit_dir)
    problems = [f"{p.relative_to(kit_dir)}: stale, run tools/build_kit.py" for p, built in outputs.items()
                if not p.is_file() or p.read_bytes() != built]
    problems += [f"{p.relative_to(kit_dir)}: has no source" for p in orphans(kit_dir, outputs)]
    problems += [m for kind, name, version, built in locked_items(kit_dir, outputs)
                 if (m := lock_problem(kit_dir, kind, name, version, built))]
    return problems + check_locks(kit_dir)


def build(kit_dir: Path) -> None:
    outputs = build_outputs(kit_dir)
    for kind, name, version, built in locked_items(kit_dir, outputs):
        record_lock(kit_dir, kind, name, version, built)
    for path, built in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(built)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 on any problem")
    parser.add_argument("--kit-dir", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    try:
        return run(args)
    except ValueError as error:
        print(f"build failed: {error}", file=sys.stderr)
        return 1


def run(args: argparse.Namespace) -> int:
    if not args.check:
        build(args.kit_dir)
        return 0
    problems = check(args.kit_dir)
    if problems:
        print("\n".join(sorted(set(problems))), file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
