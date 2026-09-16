#!/usr/bin/env bash
# TrustLedger MT5 Bridge — Xvfb-isolated launcher
# Runs Wine+MT5 on virtual display :99 so the bridge survives
# physical display sleep/lock, VT switches, and GNOME Wayland/X11 flaps.
# Systemd bridge service ExecStarts this script (not wine directly).
set -e
XVFB_DISPLAY=":99"
XVFB_ARGS="-screen 0 1920x1080x24 -ac"
XVFB_LOG="/tmp/xvfb-99.log"

# Ensure Xvfb :99 is running (idempotent)
if ! pgrep -f "Xvfb $XVFB_DISPLAY" >/dev/null 2>&1; then
  # Clean stale lock/socket from previous crash
  rm -f "/tmp/.X${XVFB_DISPLAY#:}-lock" "/tmp/.X11-unix/X${XVFB_DISPLAY#:}" 2>/dev/null || true
  /usr/bin/Xvfb "$XVFB_DISPLAY" $XVFB_ARGS > "$XVFB_LOG" 2>&1 &
  # Wait for socket
  for i in {1..10}; do
    [ -S "/tmp/.X11-unix/X${XVFB_DISPLAY#:}" ] && break
    sleep 0.3
  done
fi

export DISPLAY="$XVFB_DISPLAY"
export WINEPREFIX="/home/prasath/.mt5"
# Xvfb with -ac needs no XAUTHORITY
unset XAUTHORITY
cd "/media/prasath/Local disk(E:)/Softwares/Obsidian/My Vault/MT Software/trustledger_repo_skeleton/trustledger"
# Hand off to Wine Python bridge (replaces this shell, keeps systemd cgroup)
exec wine "/home/prasath/.mt5/drive_c/Python312/python.exe" -m uvicorn bridge.mt5_bridge:app --host 0.0.0.0 --port 8001
