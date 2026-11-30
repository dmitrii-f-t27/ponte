#!/bin/zsh
# Stop background br-caller Studio server and optional tunnel

PROJECT_DIR="/Volumes/SSDD/PROGS/br-caller"
LOG_DIR="$PROJECT_DIR/.cache/logs"

if [[ -f "$LOG_DIR/server.pid" ]]; then
  kill "$(cat "$LOG_DIR/server.pid")" >/dev/null 2>&1 || true
  rm -f "$LOG_DIR/server.pid"
fi

pkill -f "br-caller ui" >/dev/null 2>&1 || true
pkill -f "br-caller serve" >/dev/null 2>&1 || true

if [[ -f "$LOG_DIR/tunnel.pid" ]]; then
  kill "$(cat "$LOG_DIR/tunnel.pid")" >/dev/null 2>&1 || true
  rm -f "$LOG_DIR/tunnel.pid"
fi

echo "Ponte background services stopped."
