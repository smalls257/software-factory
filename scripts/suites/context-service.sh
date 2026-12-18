#!/usr/bin/env bash
# The ONE canonical context-service suite invocation.
#
# Runs from context-service/ because pytest.ini and the `src.` import prefix
# both assume it. The repo root reaches sys.path via context-service/tests/
# conftest.py, NOT via cwd — that difference is what took this 647-test job
# down at collection with ModuleNotFoundError.
#
# Violation prevented: Silent Fallback. pytest exits 0 on a zero-collection
# run, so the floor check below is what distinguishes "647 passed" from a
# conftest-level skipif turning the whole suite off.
set -euo pipefail
REPO_ROOT="$(git rev-parse --show-toplevel)"
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"
elif [ -x "$REPO_ROOT/.venv/bin/python" ]; then PY="$REPO_ROOT/.venv/bin/python"
else PY=python
fi
cd "$REPO_ROOT/context-service"
LOG="$(mktemp -t context-service-suite-XXXXXX.log)"
trap 'rm -f "$LOG"' EXIT
set +e
"$PY" -m pytest tests -m "not integration" "$@" | tee "$LOG"
status=${PIPESTATUS[0]}
"$PY" "$REPO_ROOT/scripts/gates/assert_suite_floor.py" context-service "$LOG"
floor_status=$?
set -e

# The suite's own failure is the real signal — report it, not the floor
# checker's generic 1, so a caller reading the exit code sees what actually
# broke. The floor still ran and printed its own OK/FAIL line above either way.
if [ "$status" -ne 0 ]; then
  exit "$status"
fi
exit "$floor_status"
