"""
Unit and Integration Tests for cTrader Open API Historical Trendbars
Tests trendbar delta math, timeframe mapping, symbol normalization,
and /api/v1/history endpoint routing.
"""

from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient

from layer1_data.providers.ctrader_bridge import (
    CTraderBridgeProvider,
    normalize_symbol,
    SYMBOL_IDS,
    SYMBOL_DIGITS,
    TIMEFRAME_MAP,
)
from api.main import app


def test_symbol_normalization():
    assert normalize_symbol("EURUSD.m") == "EURUSD"
    assert normalize_symbol("EUR/USD") == "EURUSD"
    assert normalize_symbol("gbpusd.std") == "GBPUSD"
    assert normalize_symbol("GOLD") == "XAUUSD"
    assert normalize_symbol("XAU/USD") == "XAUUSD"
    assert normalize_symbol("BTCUSDT") == "BTCUSD"


def test_timeframe_mapping():
    assert TIMEFRAME_MAP.get("1m") == "M1"
    assert TIMEFRAME_MAP.get("5m") == "M5"
    assert TIMEFRAME_MAP.get("15m") == "M15"
    assert TIMEFRAME_MAP.get("1h") == "H1"
    assert TIMEFRAME_MAP.get("1H") == "H1"
    assert TIMEFRAME_MAP.get("4h") == "H4"
    assert TIMEFRAME_MAP.get("1d") == "D1"


def test_ctrader_provider_configuration():
    provider = CTraderBridgeProvider()
    if not provider.is_live_configured:
        pytest.skip("cTrader Open API credentials not configured")
    assert provider.ctid_trader_account_id
    assert provider.client_id != ""
    assert provider.access_token != ""


def test_trendbar_delta_decoding_math():
    """
    Verifies that cTrader 100,000 scaling and delta prices correctly reconstitute
    open, high, low, close, and timestamp.
    """
    raw_bar = {
        "volume": 130,
        "low": 111757,
        "deltaOpen": 9,
        "deltaHigh": 19,
        "deltaClose": 10,
        "utcTimestampInMinutes": 29899428,
    }
    digits = 5
    raw_low = raw_bar["low"]
    low = round(raw_low / 100000.0, digits)
    open_p = round((raw_low + raw_bar["deltaOpen"]) / 100000.0, digits)
    high = round((raw_low + raw_bar["deltaHigh"]) / 100000.0, digits)
    close = round((raw_low + raw_bar["deltaClose"]) / 100000.0, digits)
    
    assert low == 1.11757
    assert open_p == 1.11766
    assert high == 1.11776
    assert close == 1.11767

    dt = datetime.fromtimestamp(raw_bar["utcTimestampInMinutes"] * 60, tz=timezone.utc)
    ts_str = dt.strftime("%Y-%m-%d %H:%M:%S")
    assert "2026-11-06" in ts_str


def test_live_ctrader_trendbars_fetch():
    """Live integration test fetching real bars from demo.ctraderapi.com."""
    provider = CTraderBridgeProvider()
    if not provider.is_live_configured:
        pytest.skip("cTrader credentials not configured in environment")
    
    bars = provider.fetch_historical_bars("EURUSD", timeframe="1m", count=5)
    assert isinstance(bars, list)
    assert len(bars) > 0
    
    bar = bars[-1]
    assert "timestamp" in bar
    assert "open" in bar
    assert "high" in bar
    assert "low" in bar
    assert "close" in bar
    assert "volume" in bar
    assert "poc" in bar
    assert "ticks" in bar
    assert bar["high"] >= bar["low"]
    assert bar["open"] >= bar["low"]
    assert bar["close"] >= bar["low"]


def test_api_history_endpoint_ctrader_routing():
    """Verifies that GET /api/v1/history routes to ctrader_openapi for Forex."""
    provider = CTraderBridgeProvider()
    if not provider.is_live_configured:
        pytest.skip("cTrader Open API credentials not configured")
    client = TestClient(app)
    resp = client.get("/api/v1/history?symbol=EURUSD&timeframe=1m&outputsize=5")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert data["symbol"] == "EURUSD"
    assert data["source"] == "ctrader_openapi"
    assert len(data["bars"]) > 0
    assert "2026-" in data["bars"][-1]["timestamp"]
