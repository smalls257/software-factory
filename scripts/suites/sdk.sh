#!/usr/bin/env bash
# The ONE canonical sdk suite invocation.
#
# The explicit `sdk/tests` path is deliberate: sdk/pyproject.toml's
# testpaths=["tests"] only applies when pytest gets no path argument, and this
# suite went unselected by every CI job for months (tracker #81).
#
# Violation prevented: Silent Fallback. pytest exits 0 on a zero-collection
# run — the exact confusion that let this suite go unselected for months — so
# the floor check below is what distinguishes "127 passed" from nothing ran.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"
elif [ -x .venv/bin/python ]; then PY=.venv/bin/python
else PY=python
fi
LOG="$(mktemp -t sdk-suite-XXXXXX.log)"
trap 'rm -f "$LOG"' EXIT
set +e
"$PY" -m pytest sdk/tests "$@" | tee "$LOG"
status=${PIPESTATUS[0]}
"$PY" "$(git rev-parse --show-toplevel)/scripts/gates/assert_suite_floor.py" sdk "$LOG"
floor_status=$?
set -e

# The suite's own failure is the real signal — report it, not the floor
# checker's generic 1, so a caller reading the exit code sees what actually
# broke. The floor still ran and printed its own OK/FAIL line above either way.
if [ "$status" -ne 0 ]; then
  exit "$status"
fi
exit "$floor_status"
