#!/usr/bin/env bash
# One-command developer launcher for Software Factory Studio + Host Claude Bridge.
# Usage: ./scripts/studio-up.sh [--with-langfuse] [--stop]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

BRIDGE_PORT="${HOST_CLI_BRIDGE_PORT:-8099}"
# `factory init` writes the per-install token to .env; there is deliberately no built-in default.
BRIDGE_TOKEN="${HOST_CLI_BRIDGE_TOKEN:-$(sed -n 's/^HOST_CLI_BRIDGE_TOKEN=//p' "$REPO_ROOT/.env" 2>/dev/null | head -n1)}"
PID_FILE="$REPO_ROOT/.local-claude-bridge.pid"
LOG_FILE="/tmp/local-claude-bridge.log"

WITH_LANGFUSE=0
STOP_ONLY=0

usage() {
  echo "Usage: ./scripts/studio-up.sh [--with-langfuse] [--stop]"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --with-langfuse) WITH_LANGFUSE=1; shift ;;
    --stop) STOP_ONLY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

stop_bridge() {
  if [ ! -f "$PID_FILE" ]; then
    echo "[studio-up] Local Claude bridge is not running (no $PID_FILE)."
    return 0
  fi
  local pid
  pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    echo "[studio-up] Stopping local Claude bridge (PID $pid)..."
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 15); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$PID_FILE"
  echo "[studio-up] Local Claude bridge stopped."
}

if [ "$STOP_ONLY" -eq 1 ]; then
  stop_bridge
  exit 0
fi

resolve_python() {
  if [ -x "$REPO_ROOT/.venv/bin/python" ]; then
    printf '%s\n' "$REPO_ROOT/.venv/bin/python"
  else
    command -v python3
  fi
}

start_compose() {
  if [ -z "${GITHUB_TOKEN:-}" ] && command -v gh >/dev/null 2>&1; then
    local gh_tok
    gh_tok="$(gh auth token 2>/dev/null || true)"
    if [ -n "$gh_tok" ]; then
      export GITHUB_TOKEN="$gh_tok"
      export GH_TOKEN="${GH_TOKEN:-$gh_tok}"
    fi
  fi
  if [ "$WITH_LANGFUSE" -eq 1 ]; then
    echo "[studio-up] Starting Docker stack WITH Langfuse observability profile..."
    docker compose --profile observability up -d
  else
    echo "[studio-up] Starting Docker stack (Langfuse OFF by default for light laptop footprint)..."
    docker compose up -d
  fi
}

start_bridge() {
  if [ -f "$PID_FILE" ]; then
    local existing_pid
    existing_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$existing_pid" ] && kill -0 "$existing_pid" 2>/dev/null; then
      echo "[studio-up] Local Claude bridge already running (PID $existing_pid)."
      return 0
    fi
    rm -f "$PID_FILE"
  fi
  if [ -z "$BRIDGE_TOKEN" ]; then
    echo "[studio-up] HOST_CLI_BRIDGE_TOKEN is empty; run 'factory init' to generate one." >&2
    return 1
  fi
  local py_bin
  py_bin="$(resolve_python)"
  echo "[studio-up] Starting local Claude bridge on 127.0.0.1:${BRIDGE_PORT} (log: ${LOG_FILE})..."
  HOST_CLI_BRIDGE_PORT="$BRIDGE_PORT" HOST_CLI_BRIDGE_TOKEN="$BRIDGE_TOKEN" \
    nohup "$py_bin" "$REPO_ROOT/scripts/local_claude_bridge.py" >> "$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"
}

wait_for_url() {
  local label="$1" url="$2" attempts="$3" header="${4:-}"
  for _ in $(seq 1 "$attempts"); do
    if [ -n "$header" ]; then
      curl -fsS -H "$header" "$url" >/dev/null 2>&1 && { echo "[studio-up] Verified $label ($url)"; return 0; }
    else
      curl -fsS "$url" >/dev/null 2>&1 && { echo "[studio-up] Verified $label ($url)"; return 0; }
    fi
    sleep 1
  done
  echo "[studio-up] ERROR: $label did not become healthy at $url" >&2
  return 1
}

start_compose
start_bridge
wait_for_url "local Claude bridge" "http://127.0.0.1:${BRIDGE_PORT}/v1/health" 15 "X-Bridge-Token: ${BRIDGE_TOKEN}"
wait_for_url "Studio frontend/orchestrator" "http://localhost:3000/health" 45
echo "[studio-up] Studio ready at http://localhost:3000 (bridge: http://127.0.0.1:${BRIDGE_PORT})"
