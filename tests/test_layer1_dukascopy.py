import struct
import lzma
import pytest
import logging
from unittest.mock import patch, MagicMock
from datetime import datetime

from layer1_data.providers.dukascopy import DukascopyProvider

def create_mock_bi5_payload() -> bytes:
    """Creates a compressed .bi5 payload with 3 ticks."""
    ticks_data = b""
    # Tick 1: +1000ms
    ticks_data += struct.pack('>IIIff', 1000, 110000, 109900, 1.5, 2.0)
    # Tick 2: +2000ms
    ticks_data += struct.pack('>IIIff', 2000, 110010, 109910, 1.0, 1.5)
    # Tick 3: +10000ms (creates a gap > 5s to trigger detect_gaps logging)
    ticks_data += struct.pack('>IIIff', 10000, 110020, 109920, 2.5, 3.0)
    
    return lzma.compress(ticks_data, format=lzma.FORMAT_ALONE)

def test_dukascopy_provider_get_historical_with_realistic_sample(caplog):
    """
    SRS ref: FR-1
    Tests that the DukascopyProvider correctly decompresses and parses the .bi5 binary
    format into Tick objects, and correctly runs them through the gap detector.
    """
    provider = DukascopyProvider()
    start = datetime(2024, 1, 1, 0, 0, 0)
    end = datetime(2024, 1, 1, 1, 0, 0)
    
    payload = create_mock_bi5_payload()
    
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.content = payload
    
    with caplog.at_level(logging.WARNING):
        with patch("layer1_data.providers.dukascopy.requests.get", return_value=mock_response) as mock_get:
            ticks = provider.get_historical("EURUSD", start, end)
            
            # Verify request URL format (note: month is 0-indexed, so Jan = 00)
            mock_get.assert_called_once()
            called_url = mock_get.call_args[0][0]
            assert "EURUSD/2024/00/01/00h_ticks.bi5" in called_url
            
            # Verify parsed ticks
            assert len(ticks) == 3
            
            # Tick 1
            assert ticks[0].instrument == "EURUSD"
            assert ticks[0].ask == 1.10000
            assert ticks[0].bid == 1.09900
            assert ticks[0].timestamp == datetime(2024, 1, 1, 0, 0, 1)
            assert ticks[0].source == "dukascopy"

            # Verify gap detection triggered log warning (gap of 8s > 5s)
            assert any("Detected 1 gaps in EURUSD" in record.message for record in caplog.records)

def test_dukascopy_multiplier():
    """
    SRS ref: FR-1
    Tests that the provider applies correct point size normalizations.
    """
    provider = DukascopyProvider()
    assert provider._get_multiplier("EUR/USD") == 100000.0
    assert provider._get_multiplier("USD/JPY") == 1000.0
    assert provider._get_multiplier("XAUUSD") == 1000.0


def test_dukascopy_url_construction_boundaries():
    """
    SRS ref: FR-1
    Tests that the provider correctly constructs URLs across boundary conditions
    such as December to January (month indexing) and Leap Year days.
    """
    provider = DukascopyProvider()
    
    # December 31 -> Jan 1 boundary
    # Dec 31, 2023 23:00 UTC
    dt_dec = datetime(2023, 12, 31, 23, 0, 0)
    # Jan 1, 2024 00:00 UTC
    dt_jan = datetime(2024, 1, 1, 0, 0, 0)
    
    from datetime import timedelta
    # We patch requests.get to capture the URL
    with patch("layer1_data.providers.dukascopy.requests.get") as mock_get:
        mock_get.return_value.status_code = 404  # simplify loop termination
        provider.get_historical("EURUSD", dt_dec, dt_jan + timedelta(hours=1))
        
        urls = [call[0][0] for call in mock_get.call_args_list]
        # Dec 31, 2023 23:00 -> Month index 11 (0-based)
        # Jan 1, 2024 00:00 -> Month index 00 (0-based)
        assert any("EURUSD/2023/11/31/23h_ticks.bi5" in u for u in urls)
        assert any("EURUSD/2024/00/01/00h_ticks.bi5" in u for u in urls)

    # Leap year boundary: Feb 29, 2024
    dt_leap = datetime(2024, 2, 29, 12, 0, 0)
    with patch("layer1_data.providers.dukascopy.requests.get") as mock_get:
        mock_get.return_value.status_code = 404
        provider.get_historical("EURUSD", dt_leap, dt_leap + timedelta(hours=1))
        url = mock_get.call_args[0][0]
        # Feb is month index 01 (0-based)
        assert "EURUSD/2024/01/29/12h_ticks.bi5" in url


def test_utc_timestamp_reconstruction():
    """
    SRS ref: FR-1
    Verifies that the absolute UTC timestamp is correctly reconstructed 
    by adding the millisecond offset from the start of the hour.
    """
    provider = DukascopyProvider()
    start = datetime(2024, 1, 8, 10, 0, 0)
    end = datetime(2024, 1, 8, 11, 0, 0)
    
    # 1 tick with offset 360000 ms (6 minutes)
    ticks_data = struct.pack('>IIIff', 360000, 110000, 109900, 1.0, 1.0)
    payload = lzma.compress(ticks_data, format=lzma.FORMAT_ALONE)
    
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.content = payload
    
    with patch("layer1_data.providers.dukascopy.requests.get", return_value=mock_response):
        ticks = provider.get_historical("EURUSD", start, end)
        assert len(ticks) == 1
        # 10:00:00 + 6 minutes = 10:06:00
        assert ticks[0].timestamp == datetime(2024, 1, 8, 10, 6, 0)
