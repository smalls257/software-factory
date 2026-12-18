#!/bin/bash
# Start the HTTPS cycle worker, killing any existing instance first.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_FILE="/tmp/factory-worker.log"
PID_FILE="/tmp/factory-worker.pid"

# Kill previous instance if running
if [[ -f "$PID_FILE" ]]; then
    OLD_PID=$(cat "$PID_FILE")
    if kill -0 "$OLD_PID" 2>/dev/null; then
        echo "Stopping previous worker (pid $OLD_PID)..."
        kill "$OLD_PID"
        sleep 1
    fi
    rm -f "$PID_FILE"
fi

# Also catch any stragglers not tracked by PID file
pkill -f "factory.worker_loop" 2>/dev/null || true
sleep 0.5

cd "$SCRIPT_DIR"
echo "Starting factory worker → $LOG_FILE"
nohup .venv/bin/python -m factory.worker_loop >> "$LOG_FILE" 2>&1 &
echo $! > "$PID_FILE"
echo "Worker started (pid $(cat $PID_FILE))"
echo "Logs: tail -f $LOG_FILE"
