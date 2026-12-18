#!/usr/bin/env bash
# SF-COMP-R001 — Python cyclomatic cap, CCN <= 15, per-function waivers.
#
# ONE definition of the complexity gate, shared by CI and the pre-commit hook.
# If CI and the hook each spelled this command out, they would drift, and the
# hook would start reporting a different verdict from the authority — the same
# parallel-path failure the composition plan exists to kill, in miniature.
#
# Usage: scripts/gates/check_complexity.sh [--root <repo-root>]
# Exits nonzero if any function exceeds CCN 15 and is not whitelisted.
set -euo pipefail

ROOT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --root) ROOT="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

# Never cwd (SF-GUARD-R001): a checker that scans the current directory reports
# success when run from an empty one. Anchor to the git root by default.
if [ -z "$ROOT" ]; then
  ROOT="$(git rev-parse --show-toplevel)"
fi
cd "$ROOT"

WHITELIST="$ROOT/.lizard-whitelist.txt"
[ -f "$WHITELIST" ] || { echo "missing $WHITELIST — the gate would silently exempt nothing"; exit 2; }

# Pick an interpreter that actually has lizard. lizard>=1.17 is already a
# factory dependency (factory/pyproject.toml) — no new supply chain.
PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  if [ -x "$ROOT/.venv/bin/python" ]; then PY="$ROOT/.venv/bin/python"; else PY="python3"; fi
fi
"$PY" -c 'import lizard' 2>/dev/null || { echo "lizard not importable via $PY — install with: $PY -m pip install lizard"; exit 2; }

# Targets are the three first-party Python surfaces. The exclusions are
# load-bearing, not cosmetic: factory/ contains a nested .venv whose
# site-packages otherwise contributes ~1300 findings and buries the real 11.
# Every -x MUST stay quoted or the shell globs it away and the gate goes noisy.
set +e
OUTPUT=$("$PY" -m lizard factory context-service/src sdk/src \
  --CCN 15 \
  -x '*/venv/*' \
  -x '*/.venv/*' \
  -x '*/tests/*' \
  -x '*/characterization/*' \
  -x '*/node_modules/*' \
  -x '*/.worktrees/*' \
  -x '*/worktrees/*' \
  -W "$WHITELIST" \
  -w 2>&1)
STATUS=$?
set -e

if [ $STATUS -ne 0 ] || [ -n "$OUTPUT" ]; then
  echo "$OUTPUT"
  cat <<'MSG'

SF-COMP-R001: a function exceeds cyclomatic complexity 15 (God Method).

Fix it — extract named helpers; the helper's name is the documentation.
Do NOT add a line to .lizard-whitelist.txt. That file is delete-only and
scripts/tests/test_complexity_whitelist_is_delete_only.py enforces it: the
whole point of a ratchet is that editing the number must not be cheaper than
fixing the code.
MSG
  exit 1
fi

echo "SF-COMP-R001: OK — no function over CCN 15 outside the delete-only whitelist."
