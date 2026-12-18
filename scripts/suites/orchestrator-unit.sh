#!/usr/bin/env bash
# The ONE canonical orchestrator Unit test invocation.
# Integration runs in its own CI job with Testcontainers preconditions.
#
# Violation prevented: Silent Fallback. `dotnet test` exits 0 on a
# zero-collection run, so the floor check below is what distinguishes a
# real passing Unit run from a suite that silently collected nothing.
set -euo pipefail
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

# dotnet-only script, no Python invocation of its own until now — same
# selection as the pytest suite scripts, and for the same reason: CI installs
# a setup-python interpreter, a developer machine may have no bare `python`
# on PATH at all, so this must not be hardcoded.
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"
elif [ -x "$REPO_ROOT/.venv/bin/python" ]; then PY="$REPO_ROOT/.venv/bin/python"
else PY=python
fi

# --no-build would otherwise pass on yesterday's binary and report it as today's code.
DLL=orchestrator/tests/FactoryOrchestrator.Tests.Unit/bin/Release/net9.0/FactoryOrchestrator.Tests.Unit.dll
if [ ! -f "$DLL" ] || [ -n "$(find orchestrator/src orchestrator/tests/FactoryOrchestrator.Tests.Unit -name '*.cs' -not -path '*/obj/*' -not -path '*/bin/*' -newer "$DLL" -print -quit)" ]; then
  echo "orchestrator-unit: Release build is missing or older than the source. Run: dotnet build orchestrator --configuration Release" >&2
  exit 1
fi
LOG="$(mktemp -t orchestrator-unit-suite-XXXXXX.log)"
trap 'rm -f "$LOG"' EXIT
set +e
dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Unit --no-build --configuration Release "$@" | tee "$LOG"
unit_status=${PIPESTATUS[0]}
"$PY" "$REPO_ROOT/scripts/gates/assert_suite_floor.py" orchestrator-unit "$LOG"
floor_status=$?
set -e

if [ "$unit_status" -ne 0 ]; then
  exit "$unit_status"
fi
exit "$floor_status"
