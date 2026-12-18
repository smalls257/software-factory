#!/usr/bin/env bash
# Writes ONE parentless commit holding HEAD's tree, authored by a neutral identity, to a local ref.
# Violation prevented: Forensic Coding in reverse. Every commit on a working branch carries the
# operator's name and email, so sharing a branch or PR history shares that identity; only this
# single-commit export is meant to leave the machine. It never pushes and never touches branches.
set -euo pipefail
ref="${1:?usage: export_shareable_commit.sh <ref-name, e.g. refs/share/2026-12-18>}"
case "$ref" in refs/share/*) ;; *) echo "ref must live under refs/share/" >&2; exit 2;; esac
export GIT_AUTHOR_NAME="Software Factory" GIT_AUTHOR_EMAIL="noreply@example.invalid"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
commit="$(git commit-tree 'HEAD^{tree}' -m "Software Factory snapshot")"
git update-ref "$ref" "$commit"
echo "$commit"
