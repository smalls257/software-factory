#!/usr/bin/env bash
# Run the semgrep version pinned in .semgrep/VERSION, or fail loudly.
#
# Every local gate (pre-commit hook, orchestrator/Directory.Build.targets)
# goes through here so a verdict always comes from the same rule engine CI
# installs. Candidates, first match wins: $SEMGREP_BIN (an explicit choice --
# one path, or several separated by ':' tried in order -- is the only one
# tried), else the factory venv's semgrep, then semgrep on PATH. A candidate
# whose --version fails is recorded as "unknown" and the next one is tried.
#
# The candidate's own bin dir goes first on PATH: the pip `semgrep` wrapper
# re-execs `pysemgrep` via PATH, so another install earlier on PATH (e.g.
# Homebrew) silently supplies its CLI on top of this package's core.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pinned="$(tr -d '[:space:]' < "$repo_root/.semgrep/VERSION")"

candidates=()
if [ -n "${SEMGREP_BIN:-}" ]; then
    IFS=':' read -r -a candidates <<< "$SEMGREP_BIN"
else
    common_git_dir="$(git -C "$repo_root" rev-parse --git-common-dir 2>/dev/null || true)"
    case "$common_git_dir" in
        /*) main_root="$(cd "$(dirname "$common_git_dir")" && pwd)" ;;
        ?*) main_root="$(cd "$repo_root/$(dirname "$common_git_dir")" && pwd)" ;;
        *) main_root="$repo_root" ;;
    esac
    candidates=(
        "$repo_root/.venv/bin/semgrep"
        "$main_root/.venv/bin/semgrep"
        "$repo_root/factory/.venv/bin/semgrep"
    )
    on_path="$(command -v semgrep || true)"
    [ -n "$on_path" ] && candidates+=("$on_path")
fi

found=()
# ${arr[@]+"${arr[@]}"}: bash 3.2 (macOS) treats an empty array as unbound under set -u.
for candidate in ${candidates[@]+"${candidates[@]}"}; do
    [ -x "$candidate" ] || continue
    bin_dir="$(dirname "$candidate")"
    version="$(PATH="$bin_dir:$PATH" SEMGREP_ENABLE_VERSION_CHECK=0 "$candidate" --version 2>/dev/null | tail -n 1 | tr -d '[:space:]')" || version=""
    if [ "$version" = "$pinned" ]; then
        PATH="$bin_dir:$PATH" exec "$candidate" "$@"
    fi
    found+=("$candidate=${version:-unknown}")
done

echo "[semgrep-pinned] need semgrep $pinned (.semgrep/VERSION); found: ${found[*]:-none}" >&2
echo "[semgrep-pinned] install it: pip install \"semgrep==$pinned\" (e.g. into factory/.venv), or point SEMGREP_BIN at one" >&2
exit 1
