"""
Integration tests for API — Trading Terminal endpoints
"""
import pytest
from fastapi.testclient import TestClient
from api.main import app

client = TestClient(app)


def test_api_submit_order():
    """Verifies POST /api/v1/order endpoint creates simulation positions."""
    payload = {
        "account_id": "acc_1",
        "symbol": "EUR_USD",
        "side": "BUY",
        "volume": 0.1,
        "stop_loss": 1.0800,
        "take_profit": 1.0950
    }
    response = client.post("/api/v1/order", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "ticket" in data


def test_api_close_order():
    """Verifies POST /api/v1/close endpoint removes active positions from state."""
    # First submit order
    sub_payload = {
        "account_id": "acc_1",
        "symbol": "EUR_USD",
        "side": "SELL",
        "volume": 0.2
    }
    sub_res = client.post("/api/v1/order", json=sub_payload)
    ticket = sub_res.json()["ticket"]

    # Close position
    close_payload = {
        "account_id": "acc_1",
        "ticket": ticket
    }
    response = client.post("/api/v1/close", json=close_payload)
    assert response.status_code == 200
    assert response.json()["status"] == "success"


def test_api_run_backtest():
    """Verifies POST /api/v1/run-backtest executes historical and statistical simulations."""
    payload = {
        "strategy_name": "MACrossoverStrategy",
        "instrument": "EUR_USD",
        "start_balance": 10000.0
    }
    response = client.post("/api/v1/run-backtest", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "metrics" in data
    assert "trades" in data
    assert "monte_carlo" in data
    assert "stress_test" in data
    assert data["metrics"]["total_trades"] > 0
