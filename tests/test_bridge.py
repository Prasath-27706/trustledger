"""
Unit tests for Bridge — MetaTrader 5 REST Bridge Server
"""
import pytest
from fastapi.testclient import TestClient
from bridge.mt5_bridge import app

client = TestClient(app)


def test_bridge_get_account():
    """Verifies GET /account route formatting and response structure."""
    response = client.get("/account?account_id=123456")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["account_id"] == "123456"
    assert "balance" in data
    assert "equity" in data
    assert "open_positions" in data


def test_bridge_place_order():
    """Verifies POST /order route formatting and response structure."""
    payload = {
        "account_id": "123456",
        "symbol": "EURUSD",
        "side": "BUY",
        "volume": 0.1,
        "stop_loss": 1.0800,
        "take_profit": 1.0950
    }
    response = client.post("/order", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "ticket" in data


def test_bridge_close_position():
    """Verifies POST /close route formatting and response structure."""
    payload = {
        "account_id": "123456",
        "symbol": "EURUSD"
    }
    response = client.post("/close", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"


def test_bridge_modify_position():
    """Verifies POST /modify route formatting and response structure."""
    payload = {
        "account_id": "123456",
        "symbol": "EURUSD",
        "stop_loss": 1.0820,
        "take_profit": 1.0920
    }
    response = client.post("/modify", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"


def test_bridge_get_symbols():
    """Verifies GET /symbols returns list of available broker symbol strings."""
    response = client.get("/symbols")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "symbols" in data
    assert len(data["symbols"]) > 0
    assert "EURUSD" in data["symbols"]
