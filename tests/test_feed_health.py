"""Smoke tests for the live-feed health surface and cTrader symbol routing."""

from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_feed_health_reports_primary_ctrader_path():
    response = client.get("/api/v1/feed/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["primary_feed"] == "ctrader_fix"
    assert "quote_authenticated" in data["ctrader"]
    assert "last_snapshot" in data["ctrader"]


def test_xauusd_l2_does_not_alias_to_paxgusdt():
    response = client.get("/api/v1/market/l2/snapshot?symbol=XAUUSD&provider=ctrader_fix&limit=3")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["instrument"] == "XAUUSD"
    assert data["best_bid"] < data["best_ask"]
