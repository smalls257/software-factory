#!/usr/bin/env bash
# Symlinks tracked hooks into .git/hooks/ so they run locally.
# .git/hooks/ is never cloned — this is the one-time step that makes the
# versioned copy in scripts/hooks/ actually execute on this machine.
set -euo pipefail

repo_root=$(git rev-parse --show-toplevel)
for hook in "$repo_root"/scripts/hooks/*; do
    name=$(basename "$hook")
    target="$repo_root/.git/hooks/$name"
    ln -sf "../../scripts/hooks/$name" "$target"
    echo "installed: $name -> .git/hooks/$name"
done
