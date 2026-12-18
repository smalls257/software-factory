#!/usr/bin/env bash
# Wipe the factory stack: main services, dynamically spawned sandbox containers,
# and leftover temp dirs. Pass --wipe to also drop data volumes (./data/*).
set -euo pipefail

WIPE=false
if [[ "${1:-}" == "--wipe" ]]; then
  WIPE=true
fi

cd "$(dirname "$0")/.."

echo "[teardown] Killing dynamically spawned sandbox containers ..."
# Unlabeled sandboxes predate factory.stack and are cleared here; another stack's are left running.
sandbox_ids=$(docker ps -a --filter label=factory.sandbox=true --format '{{.ID}} {{.Label "factory.stack"}}' \
  | awk '$2 == "" || $2 == "live" { print $1 }' || true)
if [[ -n "$sandbox_ids" ]]; then
  # shellcheck disable=SC2086
  docker rm -f -- $sandbox_ids
fi

echo "[teardown] Bringing down main stack ..."
if $WIPE; then
  docker compose -p software-factory down -v --remove-orphans
else
  docker compose -p software-factory down --remove-orphans
fi

echo "[teardown] Removing host temp dirs ..."
rm -rf /tmp/factory-* 2>/dev/null || true
if [[ -d "${HOME}/.software-factory/tmp" ]]; then
  find "${HOME}/.software-factory/tmp" -maxdepth 1 -name 'factory-*' -exec rm -rf {} + 2>/dev/null || true
fi

echo "[teardown] Removing shared network if orphaned ..."
docker network rm software-factory_default 2>/dev/null || true

echo "[teardown] Done."
