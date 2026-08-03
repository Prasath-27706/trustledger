"""
Unit tests for Layer 1 — TwelveData Provider
"""
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock
from layer1_data.providers.twelvedata import TwelveDataProvider
from layer1_data.schema import Tick


def test_twelvedata_provider_get_historical():
    """Verifies that TwelveDataProvider parses JSON responses from TwelveData correctly."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "meta": {"symbol": "EUR/USD"},
        "values": [
            {"datetime": "2026-07-24 10:00:00", "close": "1.0850"},
            {"datetime": "2026-07-24 10:01:00", "close": "1.0855"}
        ],
        "status": "ok"
    }

    provider = TwelveDataProvider(api_key="mock_key")
    start = datetime(2026, 7, 24, 10, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 7, 24, 10, 5, 0, tzinfo=timezone.utc)

    with patch("requests.get", return_value=mock_response) as mock_get:
        ticks = provider.get_historical("EUR_USD", start, end)

        assert len(ticks) == 2
        assert ticks[0].instrument == "EUR_USD"
        assert ticks[0].bid == 1.0850
        assert ticks[0].ask == 1.0851
        assert ticks[0].source == "twelvedata"
        assert ticks[0].timestamp == datetime(2026, 7, 24, 10, 0, 0, tzinfo=timezone.utc)

        mock_get.assert_called_once()
        args, kwargs = mock_get.call_args
        assert kwargs["params"]["symbol"] == "EUR/USD"
        assert kwargs["params"]["apikey"] == "mock_key"


def test_twelvedata_provider_stream_live():
    """Verifies that stream_live yields current pricing data successfully."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"price": "1.0862"}

    provider = TwelveDataProvider(api_key="mock_key")

    with patch("requests.get", return_value=mock_response):
        ticks = list(provider.stream_live("EUR_USD"))
        assert len(ticks) == 1
        assert ticks[0].bid == 1.0862
        assert ticks[0].ask == 1.0863
        assert ticks[0].instrument == "EUR_USD"
