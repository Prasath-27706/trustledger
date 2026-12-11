"""Shared pytest configuration.

Database-backed tests are skipped automatically when no local PostgreSQL is
reachable, so a reviewer can run the lightweight suite on a stock laptop.
"""

from __future__ import annotations

import os
import socket
from urllib.parse import urlparse

import pytest

_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://trustledger:changeme@localhost:5432/trustledger",
)


def _postgres_available() -> bool:
    try:
        parsed = urlparse(_DB_URL)
        host = parsed.hostname or "localhost"
        port = parsed.port or 5432
        with socket.create_connection((host, port), timeout=0.4):
            return True
    except OSError:
        return False


def pytest_collection_modifyitems(config, items):
    if _postgres_available():
        return
    skip = pytest.mark.skip(reason="PostgreSQL not available; DB-backed test skipped")
    for item in items:
        path = str(getattr(item, "fspath", ""))
        if "test_layer0_idempotency" in path or "provenance_db" in path:
            item.add_marker(skip)
