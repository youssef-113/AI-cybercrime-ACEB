#!/usr/bin/env bash
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOGDIR="$PROJECT_DIR/logs"

echo "Service Status"
echo "══════════════"

for pidfile in "$LOGDIR"/*.pid; do
    [ -f "$pidfile" ] || continue
    name=$(basename "$pidfile" .pid)
    pid=$(cat "$pidfile" 2>/dev/null)
    if kill -0 "$pid" 2>/dev/null; then
        echo "  ✓ $name (PID $pid) — running"
    else
        echo "  ✗ $name (PID $pid) — NOT running"
    fi
done
