#!/usr/bin/env bash
# TrustLedger static dashboard launcher.
# Serves the frontend directory on :8080. Idempotent.
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/common.sh"

if port_in_use "$TL_FRONTEND_PORT"; then
    echo "[frontend] already listening on :$TL_FRONTEND_PORT (pid $(pid_on_port "$TL_FRONTEND_PORT"))"
    exit 0
fi

echo "[frontend] starting static dashboard on :$TL_FRONTEND_PORT ..."
cd "$TL_REPO/frontend"
nohup "$TL_SYSPY" -m http.server "$TL_FRONTEND_PORT" --bind 0.0.0.0 \
    > "$TL_LOG_DIR/frontend.log" 2>&1 &
echo $! > "$TL_LOG_DIR/frontend.pid"
echo "[frontend] pid $! — log: $TL_LOG_DIR/frontend.log"
