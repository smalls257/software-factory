#!/usr/bin/env bash
# The ONE canonical factory suite invocation. CI and humans run this same file.
#
# Violation prevented: Silent Fallback, twice over. Invocation drift (a
# different cwd or a missing marker filter) produces failures that read as repo
# defects; and pytest exits 0 on a zero-collection run, so the floor check below
# is what distinguishes "1433 passed" from "a skipif turned the suite off".
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"
elif [ -x .venv/bin/python ]; then PY=.venv/bin/python
else PY=python
fi
LOG="$(mktemp -t factory-suite-XXXXXX.log)"
trap 'rm -f "$LOG"' EXIT
set +e
"$PY" -m pytest factory/tests -m "not integration and not check_fixture" "$@" | tee "$LOG"
status=${PIPESTATUS[0]}
"$PY" "$(git rev-parse --show-toplevel)/scripts/gates/assert_suite_floor.py" factory "$LOG"
floor_status=$?
set -e

# The suite's own failure is the real signal — report it, not the floor
# checker's generic 1, so a caller reading the exit code sees what actually
# broke. The floor still ran and printed its own OK/FAIL line above either way.
if [ "$status" -ne 0 ]; then
  exit "$status"
fi
exit "$floor_status"
