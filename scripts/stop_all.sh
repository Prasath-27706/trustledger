#!/usr/bin/env bash
# Stop all TrustLedger services (bridge, api, frontend).
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/common.sh"

# When managed by systemd, prefer systemctl stop.
stop_via_systemd() {
    local unit="$1" name="$2"
    if systemctl --user is-active "$unit" >/dev/null 2>&1; then
        systemctl --user stop "$unit" 2>/dev/null && echo "[$name] stopped via systemd" || true
    fi
}

stop_via_systemd trustledger-bridge.service bridge
stop_via_systemd trustledger-api.service api
stop_via_systemd trustledger-frontend.service frontend

# Also kill any lingering manual processes on the ports.
kill_port() {
    local port="$1" name="$2"
    local pids
    pids=$(ss -ltnp 2>/dev/null | awk -v p=":$port " '$0 ~ p' | grep -oP 'pid=\K[0-9]+' | sort -u)
    for pid in $pids; do
        echo "[$name] killing orphan pid $pid on :$port"
        kill -9 "$pid" 2>/dev/null
    done
}

kill_port "$TL_FRONTEND_PORT" frontend
kill_port "$TL_API_PORT" api
kill_port "$TL_BRIDGE_PORT" bridge
echo "=== all stopped ==="
