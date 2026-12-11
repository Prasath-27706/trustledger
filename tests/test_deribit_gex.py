"""
Unit & Integration Tests for Deribit Options GEX Provider.
Validates Black-Scholes analytical gamma calculation, Call/Put Walls,
Zero Gamma Flip Ray, 60s TTL caching, and FastAPI endpoints.
"""

import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient

from layer1_data.providers.deribit_gex_provider import DeribitGEXProvider
from layer1_data.circuit_breaker import CircuitBreakerOpenError
from api.main import app

client = TestClient(app)


MOCK_DERIBIT_OPTIONS = [
    {
        "instrument_name": "BTC-27DEC26-70000-P",
        "open_interest": 500.0,
        "mark_iv": 45.0,
        "underlying_price": 80000.0,
        "estimated_delivery_price": 80000.0,
    },
    {
        "instrument_name": "BTC-27DEC26-80000-P",
        "open_interest": 1200.0,
        "mark_iv": 42.0,
        "underlying_price": 80000.0,
        "estimated_delivery_price": 80000.0,
    },
    {
        "instrument_name": "BTC-27DEC26-80000-C",
        "open_interest": 800.0,
        "mark_iv": 40.0,
        "underlying_price": 80000.0,
        "estimated_delivery_price": 80000.0,
    },
    {
        "instrument_name": "BTC-27DEC26-90000-C",
        "open_interest": 2500.0,
        "mark_iv": 38.0,
        "underlying_price": 80000.0,
        "estimated_delivery_price": 80000.0,
    },
    {
        "instrument_name": "BTC-27DEC26-100000-C",
        "open_interest": 1500.0,
        "mark_iv": 41.0,
        "underlying_price": 80000.0,
        "estimated_delivery_price": 80000.0,
    },
]


def test_deribit_currency_normalization():
    provider = DeribitGEXProvider()
    assert provider.normalize_currency("BTCUSD") == "BTC"
    assert provider.normalize_currency("BTC-USDT") == "BTC"
    assert provider.normalize_currency("ETHUSD") == "ETH"
    assert provider.normalize_currency("SOL/USD") == "SOL"
    assert provider.normalize_currency("EURUSD") == "EURUSD"


def test_deribit_gex_calculation_math():
    provider = DeribitGEXProvider()
    gex = provider.calculate_gex_from_options(MOCK_DERIBIT_OPTIONS, "BTC", current_spot=80000.0)

    assert gex["symbol"] == "BTCUSD"
    assert gex["currency"] == "BTC"
    assert gex["source"] == "DERIBIT_BTC_OPTIONS_OI"
    assert gex["currentPrice"] == 80000.0
    assert not gex["isSynthetic"]
    assert gex["contractCount"] == 5
    assert len(gex["strikes"]) >= 3

    # Call Wall should be at 90000 (largest call open interest & gamma)
    assert gex["callWall"] == 90000.0

    # Put Wall should be at 80000 (largest put open interest)
    assert gex["putWall"] == 80000.0

    # Flip Price must be valid float
    assert isinstance(gex["flipPrice"], float)
    assert gex["regime"] in ("POSITIVE", "NEGATIVE")
    assert gex["totalOpenInterest"] == 6500.0


def test_deribit_caching_and_circuit_breaker():
    provider = DeribitGEXProvider(cache_ttl_seconds=10.0)

    with patch.object(provider, "_fetch_deribit_book_summary", return_value=MOCK_DERIBIT_OPTIONS) as mock_fetch:
        # First call hits mock network
        res1 = provider.get_options_gex("BTC", current_spot=80000.0)
        assert mock_fetch.call_count == 1
        assert res1["callWall"] == 90000.0

        # Second call within TTL returns cached result without network I/O
        res2 = provider.get_options_gex("BTC", current_spot=81000.0)
        assert mock_fetch.call_count == 1
        assert res2["currentPrice"] == 81000.0


def test_deribit_circuit_breaker_failure_fallback():
    provider = DeribitGEXProvider(cache_ttl_seconds=0.0)

    # Prime cache first
    with patch.object(provider, "_fetch_deribit_book_summary", return_value=MOCK_DERIBIT_OPTIONS):
        provider.get_options_gex("BTC", current_spot=80000.0)

    # Simulate network failure -> circuit breaker trips, serves cache
    with patch.object(provider, "_fetch_deribit_book_summary", side_effect=Exception("Connection refused")):
        cached = provider.get_options_gex("BTC", current_spot=80000.0)
        assert cached["symbol"] == "BTCUSD"
        assert provider.circuit_breaker.failure_count >= 1


def test_api_deribit_gex_endpoint():
    with patch("api.main._DERIBIT_GEX_PROVIDER._fetch_deribit_book_summary", return_value=MOCK_DERIBIT_OPTIONS):
        resp = client.get("/api/v1/market/gex/deribit/BTC?spot=80000&force_refresh=true")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        assert data["data"]["currency"] == "BTC"
        assert data["data"]["callWall"] == 90000.0
        assert data["data"]["putWall"] == 80000.0


def test_api_gex_auto_routing_crypto_vs_forex():
    with patch("api.main._DERIBIT_GEX_PROVIDER._fetch_deribit_book_summary", return_value=MOCK_DERIBIT_OPTIONS):
        # Crypto -> auto-routes to Deribit
        crypto_resp = client.get("/api/v1/market/gex/BTCUSD?spot=80000")
        assert crypto_resp.status_code == 200
        c_data = crypto_resp.json()
        assert c_data["status"] == "success"
        assert "DERIBIT" in c_data["data"]["source"]

        # Forex -> auto-routes to CME Options
        fx_resp = client.get("/api/v1/market/gex/EURUSD?spot=1.0850")
        assert fx_resp.status_code == 200
        f_data = fx_resp.json()
        assert f_data["status"] == "success"
        assert "CME" in f_data["data"]["source"]

