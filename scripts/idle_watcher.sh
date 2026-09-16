#!/usr/bin/env bash
# TrustLedger idle watcher — dynamic start/stop for local 8GB host
# Keeps RAM free when you are NOT working in the vault folder and NOT
# browsing localhost:8080. Starts API+Bridge(+frontend) when you ARE.
#
# Triggers:
#   editor_open = VS Code (with vault open) OR Antigravity (inside VS Code)
#                 OR opencode (inside VS Code OR standalone terminal with cwd = vault)
#   browser_open = ESTAB TCP to :8080 (frontend) OR :8000 (api) OR :8001 (bridge)
# Keep alive if editor_open OR browser_open, else stop after GRACE_SEC.
#
# Marker file touched by .vscode/tasks.json on folderOpen. Watcher also
# checks live pids so a stale marker does not keep services forever.

set -u
VAULT="/media/prasath/Local disk(E:)/Softwares/Obsidian/My Vault/MT Software"
MARKER="/tmp/.trustledger-editor-open"
GRACE_SEC=30
POLL_SEC=5

# Counters for grace
idle_ticks=0
grace_ticks=$(( GRACE_SEC / POLL_SEC ))

log() { echo "[watcher $(date +%H:%M:%S)] $*" ; }

is_editor_open() {
  # 1. VS Code / Antigravity inside VS Code: any "code" process whose cwd or open file is under VAULT
  #    We use lsof cwd check + marker mtime < 120s as signal.
  local editor_pid_exists=0

  # Marker touched by tasks.json on folderOpen — consider recent (<65s) as hint
  if [[ -f "$MARKER" ]]; then
    local age
    age=$(($(date +%s) - $(stat -c %Y "$MARKER" 2>/dev/null || echo 0)))
    if (( age < 65 )); then
      if pgrep -x "code" >/dev/null 2>&1; then
        if lsof -a -c code 2>/dev/null | grep -q "MT Software"; then
          editor_pid_exists=1
        fi
      fi
    else
      rm -f "$MARKER" 2>/dev/null || true
    fi
  fi

  if (( editor_pid_exists == 1 )); then
    return 0
  fi

  # 1b. Fallback: VS Code with vault open even without marker (tasks may not have run)
  # Use any open file under VAULT (VS Code keeps vault files open), not just cwd
  if pgrep -x "code" >/dev/null 2>&1; then
    # Fast check: any code process with vault in cwd or open files
    for pid in $(pgrep -x code 2>/dev/null); do
      if readlink -f "/proc/$pid/cwd" 2>/dev/null | grep -q "MT Software"; then return 0; fi
      if tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q "MT Software"; then return 0; fi
    done
    if lsof -a -c code 2>/dev/null | grep -q "MT Software"; then
      return 0
    fi
  fi

  # 2. opencode standalone: any opencode process whose cwd is VAULT or child
  #    Check via pwdx or /proc/<pid>/cwd
  if pgrep -x "opencode" >/dev/null 2>&1; then
    for pid in $(pgrep -x opencode 2>/dev/null); do
      local cwd
      cwd=$(readlink -f "/proc/$pid/cwd" 2>/dev/null || echo "")
      if [[ "$cwd" == "$VAULT"* || "$cwd" == *"trustledger_repo_skeleton"* ]]; then
        return 0
      fi
      # also check cmdline contains vault
      if tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q "MT Software"; then
        return 0
      fi
    done
  fi

  return 1
}

is_browser_open() {
  # Heartbeat file touched by frontend JS every 15s via POST /api/v1/browser_ping
  # Tab-close accurate: file ages → browser considered closed.
  local bfile="/tmp/.trustledger-browser-open"
  if [[ -f "$bfile" ]]; then
    local age
    age=$(($(date +%s) - $(stat -c %Y "$bfile" 2>/dev/null || echo 0)))
    if (( age < 45 )); then
      return 0
    else
      rm -f "$bfile" 2>/dev/null || true
    fi
  fi
  return 1
}

ensure_started() {
  local svc="$1"
  if ! systemctl --user is-active --quiet "$svc" 2>/dev/null; then
    log "START $svc (editor or browser became active)"
    systemctl --user start "$svc" 2>/dev/null || log "failed to start $svc"
  fi
}

ensure_stopped() {
  local svc="$1"
  if systemctl --user is-active --quiet "$svc" 2>/dev/null; then
    log "STOP $svc (idle ${GRACE_SEC}s, no editor & no browser)"
    systemctl --user stop "$svc" 2>/dev/null || log "failed to stop $svc"
    # bridge also needs wineserver + Xvfb cleanup (handled by service KillMode)
    if [[ "$svc" == "trustledger-bridge.service" ]]; then
      pkill -9 Xvfb 2>/dev/null || true
      wineserver -k 2>/dev/null || true
    fi
  fi
}

log "Idle watcher started (VAULT=$VAULT, grace=${GRACE_SEC}s, poll=${POLL_SEC}s)"
# Ensure marker directory exists
touch "$MARKER" 2>/dev/null || true
rm -f "$MARKER" 2>/dev/null || true

# Initial state: ensure everything stopped until first trigger (saves RAM on boot)
# But don't stop if user just booted and already has editor open (folderOpen will have touched marker)
sleep 5

while true; do
  editor=0
  browser=0
  if is_editor_open; then editor=1; fi
  if is_browser_open; then browser=1; fi

  if (( editor == 1 || browser == 1 )); then
    idle_ticks=0
    # Need services — start API+bridge+frontend if not already
    # Frontend is light (python http.server) but we still manage it dynamically per your spec
    ensure_started "trustledger-frontend.service"
    ensure_started "trustledger-api.service"
    # Bridge is heavy; only start if editor OR browser truly needs live ticks
    # For offline Strategy Tester, API can serve without bridge (fallback), so we start bridge only if browser OR editor active AND bridge not already
    # We start it eagerly to satisfy "everything should start" per your spec
    ensure_started "trustledger-bridge.service"
  else
    idle_ticks=$(( idle_ticks + 1 ))
    if (( idle_ticks >= grace_ticks )); then
      # No editor and no browser for GRACE_SEC — kill heavy services, keep watcher itself
      ensure_stopped "trustledger-bridge.service"
      ensure_stopped "trustledger-api.service"
      ensure_stopped "trustledger-frontend.service"
      idle_ticks=$grace_ticks  # cap
    fi
  fi

  sleep "$POLL_SEC"
done
