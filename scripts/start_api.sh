#!/usr/bin/env bash
# TrustLedger FastAPI backend launcher.
# Serves the REST/WS API on :8000. Idempotent.
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/common.sh"

if port_in_use "$TL_API_PORT"; then
    echo "[api] already listening on :$TL_API_PORT (pid $(pid_on_port "$TL_API_PORT"))"
    exit 0
fi

echo "[api] starting FastAPI on :$TL_API_PORT ..."
cd "$TL_REPO"
nohup "$TL_UVICORN" api.main:app --host 0.0.0.0 --port "$TL_API_PORT" \
    > "$TL_LOG_DIR/api.log" 2>&1 &
echo $! > "$TL_LOG_DIR/api.pid"
echo "[api] pid $! — log: $TL_LOG_DIR/api.log"
