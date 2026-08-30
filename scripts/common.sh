#!/usr/bin/env bash
# Shared environment for TrustLedger service launchers.
set -u

TL_REPO="/media/prasath/Local disk(E:)/Softwares/Obsidian/My Vault/MT Software/trustledger_repo_skeleton/trustledger"
TL_LOG_DIR="${TL_LOG_DIR:-/home/prasath/.trustledger}"
mkdir -p "$TL_LOG_DIR"

TL_BRIDGE_PORT=8001
TL_API_PORT=8000
TL_FRONTEND_PORT=8080

TL_WINE=wine
TL_WINEPREFIX=/home/prasath/.mt5
TL_WINE_PY="$TL_WINEPREFIX/drive_c/Python312/python.exe"
TL_DISPLAY="${TL_DISPLAY:-:1}"

TL_CONDAPY=/home/prasath/miniconda3/bin/python3.13
TL_UVICORN=/home/prasath/miniconda3/bin/uvicorn
TL_SYSPY=python3

# Return 0 if a TCP port is already listening, else 1.
port_in_use() {
    local port="$1"
    if command -v ss >/dev/null 2>&1; then
        ss -ltn 2>/dev/null | awk '{print $4}' | grep -qE "[:.]${port}$"
    else
        (echo >/dev/tcp/127.0.0.1/"$port") >/dev/null 2>&1
    fi
}

# Extract a canonical pid for a process listening on a port.
pid_on_port() {
    local port="$1"
    ss -ltnp 2>/dev/null | awk -v p=":$port " '$0 ~ p' | grep -oP 'pid=\K[0-9]+' | sort -u | head -1
}

is_win_py_alive() {
    pgrep -f "drive_c/Python312/python.exe" >/dev/null 2>&1
}
