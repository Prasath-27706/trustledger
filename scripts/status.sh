#!/usr/bin/env bash
# Show running status of TrustLedger services.
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/common.sh"

echo "=== TrustLedger status ==="
check() {
    local port="$1" name="$2"
    if port_in_use "$port"; then
        echo "  [OK]   $name  :$port  (pid $(pid_on_port "$port"))"
    else
        echo "  [DOWN] $name  :$port"
    fi
}

check "$TL_BRIDGE_PORT" bridge
check "$TL_API_PORT" api
check "$TL_FRONTEND_PORT" frontend

echo "=== MT5 terminal ==="
if pgrep -f "terminal64.exe" >/dev/null 2>&1; then
    echo "  [OK]   MT5 terminal (wine)"
else
    echo "  [DOWN] MT5 terminal (wine) — start it before trading"
fi

echo "=== dashboard ==="
echo "  http://localhost:$TL_FRONTEND_PORT"
