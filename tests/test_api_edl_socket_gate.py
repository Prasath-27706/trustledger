"""
Unit tests for API endpoints: /api/v1/edl and /api/v1/socket-gate/inspect
"""
import pytest
from fastapi.testclient import TestClient
from api.main import app

client = TestClient(app)


def test_api_edl_endpoint():
    res = client.get("/api/v1/edl?atr=0.0050&adx=30.0&realised_volatility=0.0250")
    assert res.status_code == 200
    data = res.json()
    assert "predicted_regime" in data
    assert "beliefs" in data
    assert "total_evidence_S" in data
    assert "epistemic_uncertainty_u" in data
    assert 0.0 <= data["epistemic_uncertainty_u"] <= 1.0


def test_api_socket_gate_approved():
    payload = {
        "latency_ms": 100.0,
        "spread": 0.0001,
        "is_stale": False,
        "conformal_radius": 0.010,
        "regime": "TRENDING",
        "epistemic_uncertainty": 0.0
    }
    res = client.post("/api/v1/socket-gate/inspect", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["dispatched"] is True
    assert data["bytes_sent"] > 0
    assert data["refusal_reason"] is None
    assert "m_t" in data["metrics"]


def test_api_socket_gate_stale_feed_refusal():
    payload = {
        "latency_ms": 2500.0,
        "spread": 0.0005,
        "is_stale": True,
        "conformal_radius": 0.010,
        "regime": "HIGH_VOLATILITY",
        "epistemic_uncertainty": 0.50
    }
    res = client.post("/api/v1/socket-gate/inspect", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["dispatched"] is False
    assert data["bytes_sent"] == 0
    assert data["refusal_reason"] == "STALE_MARKET_FEED"
