"""Assert a suite's summary line clears its low-water mark.

Violation prevented: Silent Fallback. Both pytest and `dotnet test` exit 0 on a
zero-collection run, so a green job proves nothing about whether tests ran.
Floors are seeded ~10% under measured counts, raised deliberately, and lowered
only in a visible diff — the lowering is the reviewable act this gate exists to
force.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

GATES_DIR = Path(__file__).resolve().parent
FLOORS_PATH = GATES_DIR / "suite_floors.json"

_PYTEST_COUNT = re.compile(r"(\d+) (passed|failed|skipped)\b")
_DOTNET_LINE = re.compile(
    r"Failed:\s*(?P<failed>\d+),\s*Passed:\s*(?P<passed>\d+),\s*Skipped:\s*(?P<skipped>\d+)"
)


class SummaryUnparseable(RuntimeError):
    """The log carried no readable summary. Never downgrade this to zeros —
    a checker that cannot see its subject must fail, not report a reading."""


def _final_nonblank_line(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def parse_summary(text: str) -> dict[str, int]:
    # A suite script may run MULTIPLE dotnet assemblies against one log
    # (orchestrator-unit.sh: Unit, then Characterization) — each prints its
    # own "Passed! - Failed: X, Passed: Y, Skipped: Z" line. Reading only the
    # first match would silently drop every assembly after it, so every
    # match is summed rather than the first one taken.
    dotnet_matches = list(_DOTNET_LINE.finditer(text))
    if dotnet_matches:
        counts = {"passed": 0, "failed": 0, "skipped": 0}
        for match in dotnet_matches:
            for key in counts:
                counts[key] += int(match.group(key))
        return counts

    # pytest prints exactly one summary line, and it is always the LAST
    # non-blank line of a run. Scanning the whole log for `\d+ (passed|...)`
    # would also match summary-shaped substrings anywhere earlier in the
    # body (a printed warning, a test name, an unrelated log line) — binding
    # to the final line is what keeps this an identity match on the real
    # summary rather than a substring a comment could satisfy.
    final_line = _final_nonblank_line(text)
    counts = {"passed": 0, "failed": 0, "skipped": 0}
    found = False
    for number, label in _PYTEST_COUNT.findall(final_line):
        counts[label] = int(number)
        found = True
    if not found:
        raise SummaryUnparseable(
            "no pytest or dotnet summary counts found — the suite may not have run at all"
        )
    return counts


def meets_floor(counts: dict[str, int], floor: dict[str, int]) -> tuple[bool, str]:
    if counts["failed"] > 0:
        return False, f"{counts['failed']} failed"
    if counts["passed"] < floor["min_passed"]:
        return False, (
            f"only {counts['passed']} passed, floor is {floor['min_passed']} — "
            f"either tests were silently deselected/skipped, or the floor needs "
            f"lowering in this same PR with a reason"
        )
    if counts["skipped"] > floor["max_skipped"]:
        return False, (
            f"{counts['skipped']} skipped, max is {floor['max_skipped']} — "
            f"a skipif that swallows a suite looks identical to a passing run"
        )
    return True, "ok"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: assert_suite_floor.py <suite-name> <log-path>", file=sys.stderr)
        return 2
    suite, log_path = argv[1], Path(argv[2])
    floors = json.loads(FLOORS_PATH.read_text())
    if suite not in floors:
        print(f"no floor declared for suite {suite!r} in {FLOORS_PATH}", file=sys.stderr)
        return 1
    if not log_path.is_file():
        print(f"log {log_path} does not exist — nothing to verify", file=sys.stderr)
        return 1
    try:
        counts = parse_summary(log_path.read_text())
    except SummaryUnparseable as exc:
        print(f"{suite}: {exc}", file=sys.stderr)
        return 1
    ok, reason = meets_floor(counts, floors[suite])
    print(f"{suite}: {counts} floor={floors[suite]} -> {'OK' if ok else 'FAIL'} ({reason})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
