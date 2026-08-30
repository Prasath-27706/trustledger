#!/usr/bin/env bash
# Start all TrustLedger services via systemd.
# Services auto-start on login (systemd user units with linger).
# This script is a convenience shortcut / manual re-launch.
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/common.sh"

echo "=== TrustLedger start-all ==="
systemctl --user daemon-reload 2>/dev/null
systemctl --user start trustledger-bridge.service trustledger-api.service trustledger-frontend.service 2>&1
echo "=== done ==="
bash "$SCRIPT_DIR/status.sh"
