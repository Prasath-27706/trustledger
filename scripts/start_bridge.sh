#!/usr/bin/env bash
# TrustLedger MT5 Bridge launcher.
# Runs inside Wine Python, bridges HTTP on :8001 to the MT5 terminal.
# Idempotent: exits 0 silently if the bridge is already listening.
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/common.sh"

if port_in_use "$TL_BRIDGE_PORT"; then
    echo "[bridge] already listening on :$TL_BRIDGE_PORT (pid $(pid_on_port "$TL_BRIDGE_PORT"))"
    exit 0
fi

echo "[bridge] starting MT5 bridge on :$TL_BRIDGE_PORT ..."
cd "$TL_REPO"
WINEPREFIX="$TL_WINEPREFIX" DISPLAY="$TL_DISPLAY" \
    nohup "$TL_WINE" "$TL_WINE_PY" -m uvicorn bridge.mt5_bridge:app \
        --host 0.0.0.0 --port "$TL_BRIDGE_PORT" \
    > "$TL_LOG_DIR/bridge.log" 2>&1 &
echo $! > "$TL_LOG_DIR/bridge.pid"
echo "[bridge] pid $! — log: $TL_LOG_DIR/bridge.log"
