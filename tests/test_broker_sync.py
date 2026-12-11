"""
Tests — Broker Synchronization & Live Data Presentation
Validates MT5 REST bridge endpoints and FastAPI backend broker routing.
"""
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from bridge.mt5_bridge import app as mt5_app
from api.main import app as main_app, ctx


def test_mt5_bridge_endpoints():
    client = TestClient(mt5_app)
    
    # 1. Test POST /connect
    res = client.post("/connect", json={"account": "5001234", "password": "pass", "server": "DemoServer"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"

    # 2. Test GET /symbols
    res = client.get("/symbols")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert "symbols" in data
    assert len(data["symbols"]) > 0

    # 3. Test GET /history
    res = client.get("/history?symbol=EURUSD&timeframe=1m&count=50")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert data["symbol"] == "EURUSD"
    assert "bars" in data
    assert len(data["bars"]) == 50
    first_bar = data["bars"][0]
    assert "open" in first_bar
    assert "high" in first_bar
    assert "low" in first_bar
    assert "close" in first_bar
    assert "timestamp" in first_bar


def test_api_gateway_broker_connect():
    client = TestClient(main_app)

    # 1. Connect to Simulation
    res = client.post("/api/v1/broker/connect", json={"broker_name": "Simulation", "credentials": {}})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert ctx.connected_broker == "Simulation"

    class MockBridgeResponse:
        status_code = 200

        def json(self):
            return {"status": "success"}

    with (
        patch("httpx.get", return_value=MockBridgeResponse()),
        patch("httpx.post", return_value=MockBridgeResponse()),
        patch.object(ctx.bcl_facade, "connect_broker", new=AsyncMock(return_value=True)),
    ):
        res = client.post("/api/v1/broker/connect", json={"broker_name": "MT5", "credentials": {"account": "12345", "password": "pwd", "server": "srv"}})
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "success"
        assert ctx.connected_broker == "MT5"

    # Reset back to Simulation
    ctx.connected_broker = "Simulation"
    ctx.broker_credentials = {}


def test_api_gateway_symbols_and_history():
    client = TestClient(main_app)

    # 1. Test GET /api/v1/symbols
    res = client.get("/api/v1/symbols")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert "symbols" in data

    # 2. Test GET /api/v1/history
    res = client.get("/api/v1/history?symbol=EURUSD&timeframe=1m&outputsize=10")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert "bars" in data
    assert len(data["bars"]) > 0
