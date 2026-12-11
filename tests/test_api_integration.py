"""
Integration tests for API — FastAPI cockpit dashboard endpoints
"""
import pytest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from api.main import app, ctx

client = TestClient(app)


def test_api_pcrc_simulation():
    """Verifies GET /api/v1/pcrc output format and simulation stats."""
    response = client.get("/api/v1/pcrc?shock_severity=4.0&gamma=0.6&target_coverage=0.95")
    assert response.status_code == 200
    data = response.json()
    assert "labels" in data
    assert "actuals" in data
    assert "pcrc_upper" in data
    assert "pcrc_lower" in data
    assert "ewma_upper" in data
    assert "ewma_lower" in data
    assert len(data["labels"]) == 120
    assert len(data["actuals"]) == 120
    assert "empirical_coverage" in data
    assert "average_width" in data
    assert "recovery_speed" in data
    assert "loss_reduction" in data


def test_api_reecr_fusion():
    """Verifies GET /api/v1/reecr returns discounted belief masses and entropy."""
    response = client.get("/api/v1/reecr?m1_bull=0.8&m2_bear=0.5&m3_unc=0.2&regime=TRENDING")
    assert response.status_code == 200
    data = response.json()
    assert "conflict_k" in data
    assert "regime_entropy" in data
    assert "discount_factor" in data
    assert "fused_masses" in data
    assert "UP" in data["fused_masses"]
    assert "DOWN" in data["fused_masses"]
    assert "THETA" in data["fused_masses"]


def test_api_get_symbols():
    """Verifies GET /api/v1/symbols returns list of broker-offered assets."""
    response = client.get("/api/v1/symbols")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "symbols" in data
    assert len(data["symbols"]) > 0
    assert "EURUSD" in data["symbols"] or "EURUSD.m" in data["symbols"]


def test_api_get_history():
    """Verifies GET /api/v1/history returns TwelveData formatted market bar series."""
    response = client.get("/api/v1/history?symbol=EURUSD&outputsize=10")
    # Even if rate limited or offline, it should gracefully fall back to returning bars or error format
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    if data["status"] == "success":
        assert "bars" in data
        assert "symbol" in data
        assert len(data["bars"]) > 0
        bar = data["bars"][0]
        assert "timestamp" in bar
        assert "open" in bar
        assert "close" in bar
        assert "volume" in bar


def test_broker_connections():
    """Asserts POST /api/v1/broker/connect handles credential updates dynamically."""

    class MockBridgeResponse:
        status_code = 200

        def json(self):
            return {"status": "success", "equity": 10000.0, "balance": 10000.0}

    with (
        patch("httpx.get", return_value=MockBridgeResponse()),
        patch("httpx.post", return_value=MockBridgeResponse()),
        patch.object(ctx.bcl_facade, "connect_broker", new=AsyncMock(return_value=True)),
    ):
        response = client.post("/api/v1/broker/connect", json={
            "broker_name": "MT5",
            "credentials": {
                "account": "50021394",
                "password": " investor_pass",
                "server": "MetaQuotes-Demo"
            }
        })
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["connected_broker"] == "MT5"
        assert data["account_id"] == "MT5 50021394"

        status_resp = client.get("/api/v1/broker/status")
        assert status_resp.status_code == 200
        status_data = status_resp.json()
        assert status_data["connected_broker"] == "MT5"
        assert status_data["account_id"] == "MT5 50021394"
        assert status_data["has_credentials"] is True


