#!/usr/bin/env bash
# Manual MT5 GUI launcher — visible on physical display :1
# The headless bridge runs isolated on Xvfb :99 (same WINEPREFIX).
# Running a GUI on :1 while the bridge holds wineserver on :99 would clash,
# so this script temporarily stops the headless bridge, launches the GUI,
# and restores the bridge when you close the GUI (or via --headless flag).

set -e
MODE="${1:-gui}"

if [[ "$MODE" == "--help" || "$MODE" == "-h" ]]; then
  echo "Usage: launch_mt5_gui.sh [--gui|--headless]"
  echo "  --gui       Stop headless bridge, open MT5 GUI on :1 (default)"
  echo "  --headless  Ensure headless bridge is running on :99"
  exit 0
fi

if [[ "$MODE" == "--headless" ]]; then
  echo "[mt5-gui] Ensuring headless bridge on :99 ..."
  systemctl --user start trustledger-bridge.service 2>/dev/null || true
  systemctl --user start trustledger-bridge.socket 2>/dev/null || true
  echo "Headless bridge: $(systemctl --user is-active trustledger-bridge.service 2>/dev/null || echo inactive)"
  exit 0
fi

# --gui path
echo "[mt5-gui] Preparing visible MT5 GUI on DISPLAY=:1 ..."

# Pause idle watcher while GUI is visible — otherwise it would restart headless on :99 and clash
WATCHER_WAS_ACTIVE=0
if systemctl --user is-active --quiet trustledger-idle-watcher.service 2>/dev/null; then
  WATCHER_WAS_ACTIVE=1
  echo "  Pausing idle watcher ..."
  systemctl --user stop trustledger-idle-watcher.service 2>/dev/null || true
  sleep 1
fi

# If headless bridge is active, stop it to free wineserver (fast, non-blocking)
if systemctl --user is-active --quiet trustledger-bridge.service 2>/dev/null; then
  echo "  Stopping headless bridge (freeing wineserver on :99) ..."
  timeout 8 systemctl --user stop trustledger-bridge.service 2>/dev/null || true
  # Force kill any lingering Wine/Xvfb that systemd didn't reap within TimeoutStopSec
  wineserver -k 2>/dev/null || true
  pkill -9 Xvfb 2>/dev/null || true
  pkill -9 winedevice.exe 2>/dev/null || true
  sleep 1
fi

# Also kill any stale wineserver left from previous GUI
wineserver -k 2>/dev/null || true
pkill -9 Xvfb 2>/dev/null || true
sleep 1

export DISPLAY=":1"
export XAUTHORITY="/run/user/1000/gdm/Xauthority"
export WINEPREFIX="/home/prasath/.mt5"

if [[ ! -S /tmp/.X11-unix/X1 ]]; then
  echo "ERROR: Physical display :1 not found (Xorg not running). Is GNOME on tty2 active?"
  exit 1
fi

echo "  Launching terminal64.exe on :1 (close MT5 window to restore headless) ..."
# Portable flag keeps config self-contained
wine "/home/prasath/.mt5/drive_c/Program Files/MetaTrader 5/terminal64.exe" /portable &
GUI_PID=$!

# Wait for GUI to exit (user closes window)
wait $GUI_PID 2>/dev/null || true
EXIT_CODE=$?
echo "  MT5 GUI closed (exit $EXIT_CODE)."

# Restore idle watcher and headless bridge
if (( WATCHER_WAS_ACTIVE == 1 )); then
  echo "  Resuming idle watcher ..."
  systemctl --user start trustledger-idle-watcher.service 2>/dev/null || true
  sleep 2
fi
# Let watcher decide to restart bridge if editor/browser still active; also proactively ensure bridge is available
echo "  Restoring headless bridge on :99 (if needed) ..."
if pgrep -f "code.*MT Software" >/dev/null 2>&1 || [[ -f /tmp/.trustledger-editor-open ]] || [[ -f /tmp/.trustledger-browser-open ]]; then
  systemctl --user start trustledger-bridge.service 2>/dev/null || true
fi
exit $EXIT_CODE
