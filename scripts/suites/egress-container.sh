#!/usr/bin/env bash
# The F-03 egress allowlist proven against the real tinyproxy image.
#
# Violation prevented: Paper Tiger. The test skips without a Docker daemon and pytest exits 0 on an
# all-skipped file, so green CI would say nothing about the proxy. Here a skip is a failure.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"
elif [ -x .venv/bin/python ]; then PY=.venv/bin/python
else PY=python
fi
LOG="$(mktemp -t egress-container-XXXXXX.log)"
trap 'rm -f "$LOG"' EXIT
set +e
"$PY" -m pytest factory/tests/sandbox/test_egress_proxy_container.py -v -rs "$@" | tee "$LOG"
status=${PIPESTATUS[0]}
set -e
[ "$status" -eq 0 ] || exit "$status"
if grep -q "SKIPPED" "$LOG" || ! grep -q "PASSED" "$LOG"; then
  echo "egress-container: the real-tinyproxy test did not run (no Docker daemon?)" >&2
  exit 1
fi
