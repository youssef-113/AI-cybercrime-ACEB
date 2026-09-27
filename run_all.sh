#!/usr/bin/env bash
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

export PYTHONPATH="$PROJECT_DIR:$PYTHONPATH"
export CUDA_VISIBLE_DEVICES=""

# ── Source .env if present ──
if [ -f .env ]; then
    set -o allexport
    source .env
    set +o allexport
fi

# ── Activate conda environment ──
eval "$(conda shell.bash hook 2>/dev/null || conda shell.zsh hook 2>/dev/null)" || true
conda activate cybercrime || true

# ── Configurable ports (overridable via env) ──
GATEWAY_PORT="${PORT:-8000}"
OCR_PORT="${OCR_PORT:-8001}"
INTEGRATED_PORT="${INTEGRATED_PORT:-8002}"
RAG_PORT="${RAG_PORT:-8003}"
CLASSIFIER_PORT="${CLASSIFIER_PORT:-8004}"
CHAT_PORT="${CHAT_PORT:-8005}"

echo "╔══════════════════════════════════════════════════════════╗"
echo "║           Cybercrime AI System Services Launcher         ║"
echo "╠══════════════════════════════════════════════════════════╣"
echo "║ API Gateway        → http://localhost:${GATEWAY_PORT}/docs       ║"
echo "║ OCR Service        → http://localhost:${OCR_PORT}/docs        ║"
echo "║ Integrated Service → http://localhost:${INTEGRATED_PORT}/docs  ║"
echo "║ RAG Service        → http://localhost:${RAG_PORT}/docs         ║"
echo "║ Classifier Service → http://localhost:${CLASSIFIER_PORT}/docs  ║"
echo "║ Chatbot Service    → http://localhost:${CHAT_PORT}/docs        ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""

# ── Log directory ──
LOGDIR="$PROJECT_DIR/logs"
mkdir -p "$LOGDIR"

PYTHON_EXEC="${CONDA_PREFIX:-/home/joe/.conda/envs/cybercrime}/bin/python3"

# ── Helper to start a service in background ──
start_service() {
    local name=$1
    local app_path=$2
    local port=$3
    local logfile="$LOGDIR/${name}.log"
    echo "Starting $name on port $port ..."
    cd "$PROJECT_DIR"
    nohup "$PYTHON_EXEC" -m uvicorn "$app_path" --host 0.0.0.0 --port "$port" > "$logfile" 2>&1 &
    local pid=$!
    echo "$pid" > "$LOGDIR/${name}.pid"
    echo "$name started (PID $pid)"
    echo ""
}

# ── Kill any previous instances ──
for pidfile in "$LOGDIR"/*.pid; do
    [ -f "$pidfile" ] && kill "$(cat "$pidfile")" 2>/dev/null || true
done
sleep 1

# ── Start all services ──
start_service "gateway"    "api.app:app"             "$GATEWAY_PORT"
start_service "ocr"        "ocr.app:app"             "$OCR_PORT"
start_service "integrated" "integrated_service:app"  "$INTEGRATED_PORT"
start_service "rag"        "rag.app:app"             "$RAG_PORT"
start_service "classifier" "classifier.app:app"      "$CLASSIFIER_PORT"
start_service "chat"       "chat.app:app"            "$CHAT_PORT"

echo "╔══════════════════════════════════════════════════════════╗"
echo "║  All services started! Logs: $LOGDIR          ║"
echo "║                                                          ║"
echo "║  Check status:  ./status.sh                              ║"
echo "║  Stop all:      ./stop_all.sh                            ║"
echo "╚══════════════════════════════════════════════════════════╝"
