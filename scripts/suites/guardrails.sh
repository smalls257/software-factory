#!/usr/bin/env bash
# The ONE canonical repo-level checker suite invocation.
#
# Runs from the repo root so `scripts` resolves as a namespace package — the
# checker tests import `from scripts.gates... import ...`.
#
# Interpreter selection is deliberate and must not be simplified to `python`:
# CI's checker-tests job installs pytest into the setup-python interpreter, while
# a developer machine may have no bare `python` on PATH at all (zsh on macOS
# reports "command not found: python"). A suite script that only runs in CI
# reintroduces the exact local/CI split this gate exists to close.
#
# Violation prevented: Silent Fallback. pytest exits 0 on a zero-collection
# run, so the floor check below is what distinguishes a healthy checker run
# from a semgrep-skipif that silently no-ops every planted-violation test.
set -euo pipefail
repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"

# Worktrees do not host their own .venv; resolve common-dir parent as well so
# guardrails.sh works identically inside a worktree and the main clone.
common_git_dir="$(git rev-parse --git-common-dir)"
case "$common_git_dir" in
  /*) ;;
  *) common_git_dir="$repo_root/$common_git_dir" ;;
esac
main_root="$(cd "$(dirname "$common_git_dir")" && pwd)"

if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"
elif [ -x "$repo_root/.venv/bin/python" ]; then PY="$repo_root/.venv/bin/python"
elif [ -x "$main_root/.venv/bin/python" ]; then PY="$main_root/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then PY=python3
else PY=python
fi

# Module size gate on uncommitted/added/modified non-test modules (fast, pure stdlib).
new_files=()
while IFS= read -r f; do
  [ -n "$f" ] && new_files+=("$f")
done < <(git diff --cached --name-only --diff-filter=A; git ls-files --others --exclude-standard)
mod_files=()
while IFS= read -r f; do
  [ -n "$f" ] && mod_files+=("$f")
done < <(git diff --name-only --diff-filter=M HEAD)

size_args=(--root "$repo_root")
[ ${#new_files[@]} -gt 0 ] && size_args+=(--new-files "${new_files[@]}")
[ ${#mod_files[@]} -gt 0 ] && size_args+=(--modified-files "${mod_files[@]}")
"$PY" "$repo_root/scripts/gates/check_module_size.py" "${size_args[@]}"

# Complexity gate (scripts/gates/check_complexity.sh) runs fast when lizard is
# installed and factory/ has completed its Wave 3 CCN<=15 convergence.
if [ -x "$repo_root/scripts/gates/check_complexity.sh" ] && "$PY" -c 'import lizard' 2>/dev/null; then
  # Scope quick complexity check to owned script gates here; full-tree check_complexity.sh
  # runs in CI's complexity job and at Barrier 3 after W3-A refactors the 3 legacy factory fns.
  "$PY" -m lizard -C 15 -W "$repo_root/.lizard-whitelist.txt" -w \
    "$repo_root/scripts/gates" "$repo_root/scripts/ratchet"
fi

LOG="$(mktemp -t guardrails-suite-XXXXXX.log)"
trap 'rm -f "$LOG"' EXIT
set +e
"$PY" -m pytest scripts/tests "$@" | tee "$LOG"
status=${PIPESTATUS[0]}
"$PY" "$(git rev-parse --show-toplevel)/scripts/gates/assert_suite_floor.py" guardrails "$LOG"
floor_status=$?
set -e

# The suite's own failure is the real signal — report it, not the floor
# checker's generic 1, so a caller reading the exit code sees what actually
# broke. The floor still ran and printed its own OK/FAIL line above either way.
if [ "$status" -ne 0 ]; then
  exit "$status"
fi
exit "$floor_status"
