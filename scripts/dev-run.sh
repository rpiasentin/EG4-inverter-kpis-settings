#!/usr/bin/env bash
set -euo pipefail

# Run web UI and background collector together; clean up on exit.

ROOT_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT_DIR"

VENV=".venv"
PY="$VENV/bin/python"

if [ ! -x "$PY" ]; then
  echo "Virtualenv not found; run 'make venv' first" >&2
  exit 1
fi

export PYTHONPATH=src

# Ensure DB exists
$PY -c "from eg4_inverter_api.backend.db import create_all; create_all()"

echo "Starting collector (60s) and web (reload) ..."

# Start collector in background (infinite loop)
$PY -m eg4_inverter_api.backend.collector --iterations 0 --interval 60 &
PID_COLLECTOR=$!

# Start web (foreground-like via background + manual wait loop for macOS bash 3.2)
$PY -m uvicorn inverter_web.app:app --host 0.0.0.0 --port 8000 --reload &
PID_WEB=$!

cleanup() {
  echo "\nShutting down..."
  kill "$PID_WEB" 2>/dev/null || true
  kill "$PID_COLLECTOR" 2>/dev/null || true
  wait "$PID_WEB" 2>/dev/null || true
  wait "$PID_COLLECTOR" 2>/dev/null || true
}

trap cleanup INT TERM EXIT

# Portable wait loop (no wait -n on macOS bash 3.2)
COLLECTOR_WARNED=0
while true; do
  if ! kill -0 "$PID_WEB" 2>/dev/null; then
    echo "Web process exited"
    break
  fi
  if ! kill -0 "$PID_COLLECTOR" 2>/dev/null; then
    if [ "$COLLECTOR_WARNED" -eq 0 ]; then
      echo "Collector exited unexpectedly; web continues running"
      COLLECTOR_WARNED=1
    fi
  fi
  sleep 2
done
