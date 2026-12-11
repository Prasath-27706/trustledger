#!/usr/bin/env python3
"""
TrustLedger — Single-Command Universal Launcher
Starts both the FastAPI Backend (:8000) and the Frontend Dashboard (:8080).
Works across Linux, macOS, and Windows.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def check_environment():
    """Ensures .env exists; copies .env.example if missing."""
    env_file = ROOT / ".env"
    env_example = ROOT / ".env.example"
    if not env_file.exists() and env_example.exists():
        print("[INIT] No .env found. Creating default .env from .env.example...")
        shutil.copy2(env_example, env_file)


def is_port_in_use(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def main():
    print("=" * 70)
    print(" TrustLedger — Institutional Order Flow & Trading Platform")
    print("=" * 70)

    check_environment()

    # Verify python version
    if sys.version_info < (3, 10):
        print(f"[ERROR] Python 3.10+ required. Running: {sys.version.split()[0]}")
        sys.exit(1)

    api_port = 8000
    web_port = 8080

    processes: list[subprocess.Popen] = []

    def shutdown(signum=None, frame=None):
        print("\n[STOPPING] Shutting down TrustLedger servers...")
        for p in processes:
            try:
                p.terminate()
                p.wait(timeout=2.0)
            except Exception:
                p.kill()
        print("[STOPPED] Clean shutdown complete.")
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    # 1. Start Backend API (:8000) if not already active
    if not is_port_in_use(api_port):
        print(f"[START] Launching FastAPI Backend on http://localhost:{api_port}...")
        api_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", str(api_port)],
            cwd=str(ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        processes.append(api_proc)
    else:
        print(f"[INFO] API port {api_port} is already active.")

    # 2. Start Frontend Server (:8080) if not already active
    frontend_dir = ROOT / "frontend"
    if not is_port_in_use(web_port) and frontend_dir.exists():
        print(f"[START] Launching Frontend Server on http://localhost:{web_port}...")
        web_proc = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(web_port), "--directory", str(frontend_dir)],
            cwd=str(ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        processes.append(web_proc)
    else:
        print(f"[INFO] Web port {web_port} is already active.")

    time.sleep(1.5)

    print("\n" + "=" * 70)
    print(" TrustLedger is RUNNING:")
    print(f" • Dashboard UI : http://localhost:{web_port}/")
    print(f" • REST API Docs: http://localhost:{api_port}/docs")
    print(f" • Data Feeds   : cTrader FIX + Open API (Forex/Metals) & Bybit (Crypto)")
    print("=" * 70)
    print(" Press Ctrl+C to stop all servers.\n")

    try:
        while True:
            for p in processes:
                if p.poll() is not None:
                    _, err = p.communicate()
                    err_msg = err.decode("utf-8", errors="replace") if err else ""
                    print(f"[ERROR] Process exited unexpectedly: {err_msg}")
                    shutdown()
            time.sleep(1.0)
    except KeyboardInterrupt:
        shutdown()


if __name__ == "__main__":
    main()
