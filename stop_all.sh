#!/usr/bin/env bash
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOGDIR="$PROJECT_DIR/logs"

echo "Stopping all services …"

for pidfile in "$LOGDIR"/*.pid; do
    [ -f "$pidfile" ] || continue
    name=$(basename "$pidfile" .pid)
    pid=$(cat "$pidfile" 2>/dev/null)
    if kill -0 "$pid" 2>/dev/null; then
        kill "$pid" 2>/dev/null && echo "  ✗ $name stopped" || echo "  ! $name stop failed"
    else
        echo "  - $name already stopped"
    fi
    rm -f "$pidfile"
done

echo "Done."
