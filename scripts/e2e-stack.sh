#!/usr/bin/env bash
# Control the isolated browser-test stack (compose project sf-e2e).
# It shares no ports, data, or temp folder with the live stack; see docker-compose.e2e.yml.
set -euo pipefail

cd "$(dirname "$0")/.."
compose=(docker compose -p sf-e2e -f docker-compose.yml -f docker-compose.e2e.yml)

# Resolve a variable the way compose does: the shell wins, then the root .env.
resolve_compose_var() {
  local name="$1" value="${!1:-}"
  if [[ -z "$value" && -f .env ]]; then
    value="$(grep -E "^${name}=" .env | tail -n 1 | cut -d= -f2- || true)"
    value="${value%\"}"; value="${value#\"}"
  fi
  printf '%s' "$value"
}

# The worker's sandbox directories live under HOST_FACTORY_TMP and the live
# retention job prunes that tree, so the e2e stack gets a sibling of its own.
export_e2e_temp_folder() {
  local live_tmp
  live_tmp="$(resolve_compose_var HOST_FACTORY_TMP)"
  if [[ -z "$live_tmp" ]]; then
    echo "HOST_FACTORY_TMP is not set in the shell or in .env; the e2e stack derives its own temp folder from it." >&2
    exit 1
  fi
  export HOST_FACTORY_TMP="${live_tmp%/}-e2e"
  mkdir -p "$HOST_FACTORY_TMP"
  # Empty on purpose: browser tests run keyless providers only. The shell value beats the live .env.
  : >> "$HOST_FACTORY_TMP/e2e-worker-secrets.env"
  export FACTORY_SECRETS_FILE="$HOST_FACTORY_TMP/e2e-worker-secrets.env"
}

# Sandboxes are started by the worker, not by compose, so `compose down` would strand them.
remove_e2e_agent_containers() {
  local kind ids
  for kind in factory.sandbox=true factory.agent=true; do
    ids="$(docker ps -aq --filter "label=${kind}" --filter label=factory.stack=e2e)"
    # shellcheck disable=SC2086
    if [[ -n "$ids" ]]; then docker rm -f -- $ids; fi
  done
}

case "${1:-}" in
  up)     export_e2e_temp_folder; "${compose[@]}" up -d --build ;;
  down)   export_e2e_temp_folder; "${compose[@]}" down -v; remove_e2e_agent_containers ;;
  status) export_e2e_temp_folder; "${compose[@]}" ps ;;
  *)      echo "usage: $0 up|down|status" >&2; exit 2 ;;
esac
