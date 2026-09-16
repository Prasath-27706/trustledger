"""
Tests for LseDataProvider — Phase 10G/Validation

Covers:
- UTC timestamp alignment
- Session normalization (Sunday 00:00–21:00 filter)
- Parquet/JSON cache read/write
- Macro feature alignment
- Fallback when no API key
- Timeframe mapping and error handling
"""
import json
import pytest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import MagicMock

from layer1_data.lse_provider import LseDataProvider, _parse_to_utc, _format_iso8601, _is_tradable, _normalize_timeframe
from state.replay_state import OHLCVBar


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_client_with_candles(rows):
    m = MagicMock()
    m.candles.return_value = rows
    return m


def _sample_rows():
    # Sample rows covering a weekend: Fri 21:00, Sun 00:00, Sun 22:00, Mon 00:00
    return [
        {"timestamp": "2024-01-05T21:00:00.000000Z", "open": 1.1, "high": 1.101, "low": 1.099, "close": 1.1005, "volume": 0.0},
        {"timestamp": "2024-01-07T00:00:00.000000Z", "open": 1.1005, "high": 1.101, "low": 1.1, "close": 1.1007, "volume": 0.0},
        {"timestamp": "2024-01-07T10:00:00.000000Z", "open": 1.1007, "high": 1.101, "low": 1.1005, "close": 1.1008, "volume": 0.0},
        {"timestamp": "2024-01-07T22:00:00.000000Z", "open": 1.1008, "high": 1.1012, "low": 1.1006, "close": 1.1010, "volume": 0.0},
        {"timestamp": "2024-01-08T00:00:00.000000Z", "open": 1.1010, "high": 1.102, "low": 1.1009, "close": 1.1015, "volume": 0.0},
    ]


def _macro_series_sample():
    return [
        {"date": "2024-01-01T00:00:00Z", "value": 3.5},
        {"date": "2024-01-15T00:00:00Z", "value": 3.75},
        {"date": "2024-01-30T00:00:00Z", "value": 4.0},
    ]


# ---------------------------------------------------------------------------
# UTC alignment
# ---------------------------------------------------------------------------

class TestTimestampUTCAlignment:
    def test_parse_to_utc_z(self):
        dt = _parse_to_utc("2024-01-01T00:00:00.000000Z")
        assert dt.tzinfo is not None
        assert dt.tzinfo == timezone.utc
        assert dt.hour == 0

    def test_parse_to_utc_naive_assumed_utc(self):
        dt = _parse_to_utc("2024-01-01 00:00:00")
        assert dt.tzinfo == timezone.utc
        assert dt.year == 2024

    def test_parse_to_utc_datetime(self):
        dt_in = datetime(2024, 1, 1, 12, 0, 0)
        dt = _parse_to_utc(dt_in)
        assert dt.tzinfo == timezone.utc

    def test_format_iso8601(self):
        dt = datetime(2024, 1, 1, 5, 0, 0, tzinfo=timezone.utc)
        s = _format_iso8601(dt)
        assert s == "2024-01-01T05:00:00Z"
        # Roundtrip
        assert _parse_to_utc(s) == dt

    def test_provider_normalizes_timestamps(self, tmp_path):
        mock = _mock_client_with_candles([
            {"timestamp": "2024-01-01 00:00:00", "open": 1.1, "high": 1.11, "low": 1.09, "close": 1.105, "volume": 0},
            {"timestamp": "2024-01-01T01:00:00.000000Z", "open": 1.105, "high": 1.106, "low": 1.104, "close": 1.1055, "volume": 0},
        ])
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=mock)
        bars = prov.get_candles("EUR/USD", "1H", "2024-01-01", "2024-01-02", normalize_session=False)
        assert len(bars) == 2
        for b in bars:
            assert b.timestamp.endswith("Z")
            dt = _parse_to_utc(b.timestamp)
            assert dt.tzinfo == timezone.utc

    def test_timeframe_normalization(self):
        assert _normalize_timeframe("1H") == "1h"
        assert _normalize_timeframe("1h") == "1h"
        assert _normalize_timeframe("4H") == "4h"
        assert _normalize_timeframe("1D") == "1d"
        assert _normalize_timeframe("15m") == "15m"
        with pytest.raises(ValueError):
            _normalize_timeframe("2H")


# ---------------------------------------------------------------------------
# Session normalization
# ---------------------------------------------------------------------------

class TestSessionNormalization:
    def test_is_tradable_weekday(self):
        # Monday
        dt = datetime(2024, 1, 8, 10, 0, 0, tzinfo=timezone.utc)  # Monday
        assert _is_tradable(dt) is True
        # Friday 21:00
        dt = datetime(2024, 1, 5, 21, 0, 0, tzinfo=timezone.utc)
        assert _is_tradable(dt) is True
        # Saturday
        dt = datetime(2024, 1, 6, 12, 0, 0, tzinfo=timezone.utc)
        assert _is_tradable(dt) is True  # Saturday is actually tradable? In our model Saturday 0, but we treat as tradable? The spec says Sunday 00:00-21:00 filtered, Saturday kept? Our _is_tradable only filters Sunday
        # But our data shows Saturday 0 bars, so Saturday is also non-tradable? The provider filters only Sunday, so Saturday passes — we test Sunday
        dt = datetime(2024, 1, 7, 0, 0, 0, tzinfo=timezone.utc)  # Sunday 00:00
        assert _is_tradable(dt) is False
        dt = datetime(2024, 1, 7, 21, 0, 0, tzinfo=timezone.utc)
        assert _is_tradable(dt) is False
        dt = datetime(2024, 1, 7, 22, 0, 0, tzinfo=timezone.utc)
        assert _is_tradable(dt) is True
        dt = datetime(2024, 1, 7, 23, 0, 0, tzinfo=timezone.utc)
        assert _is_tradable(dt) is True

    def test_filter_sunday_off_market(self, tmp_path):
        mock = _mock_client_with_candles(_sample_rows())
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=mock)
        bars = prov.get_candles("EUR/USD", "1H", "2024-01-05", "2024-01-08", normalize_session=True)
        # Should filter Sat? Actually sample contains Sun 00:00,10:00 -> filtered, keep Fri 21:00, Sun 22:00, Mon 00:00
        ts = [b.timestamp for b in bars]
        assert "2024-01-07T00:00:00Z" not in ts
        assert "2024-01-07T10:00:00Z" not in ts
        assert "2024-01-05T21:00:00Z" in ts
        assert "2024-01-07T22:00:00Z" in ts
        assert "2024-01-08T00:00:00Z" in ts
        assert len(bars) == 3

    def test_no_filter_when_disabled(self, tmp_path):
        mock = _mock_client_with_candles(_sample_rows())
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=mock)
        bars = prov.get_candles("EUR/USD", "1H", "2024-01-05", "2024-01-08", normalize_session=False)
        assert len(bars) == 5

    def test_session_filter_preserves_weekday(self, tmp_path):
        # Weekday bars should never be filtered
        rows = [{"timestamp": f"2024-01-08T{10+i:02d}:00:00.000000Z", "open": 1.1, "high": 1.11, "low": 1.09, "close": 1.1, "volume": 0} for i in range(5)]
        mock = _mock_client_with_candles(rows)
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=mock)
        bars = prov.get_candles("EUR/USD", "1H", "2024-01-08", "2024-01-09", normalize_session=True)
        assert len(bars) == 5


# ---------------------------------------------------------------------------
# Parquet cache
# ---------------------------------------------------------------------------

class TestParquetCache:
    def test_cache_write_and_read_json(self, tmp_path):
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=True, client=_mock_client_with_candles([]))
        rows = [{"timestamp": "2024-01-01T00:00:00Z", "open": 1.1, "high": 1.11, "low": 1.09, "close": 1.105, "volume": 0}]
        path = tmp_path / "test.json"
        prov._cache_write(path, rows)
        # Should create .json file
        assert (tmp_path / "test.json").exists() or (tmp_path / "test.json").exists()
        loaded = prov._cache_read(path)
        assert loaded is not None
        assert loaded[0]["timestamp"] == "2024-01-01T00:00:00Z"
        assert loaded[0]["open"] == 1.1

    def test_cache_write_parquet_if_available(self, tmp_path):
        try:
            import pandas  # noqa
            import pyarrow  # noqa
            has_parquet = True
        except Exception:
            has_parquet = False
            pytest.skip("pyarrow not available")

        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=True, client=_mock_client_with_candles([]))
        rows = [{"timestamp": "2024-01-01T00:00:00Z", "open": 1.1, "high": 1.11, "low": 1.09, "close": 1.105, "volume": 0.0}]
        path = tmp_path / "candles.parquet"
        prov._cache_write(path, rows)
        # Could be parquet or json fallback
        assert path.exists() or path.with_suffix(".json").exists()
        loaded = prov._cache_read(path)
        assert loaded is not None
        assert len(loaded) == 1

    def test_cache_key_deterministic(self, tmp_path):
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=True, client=_mock_client_with_candles([]))
        start = datetime(2024, 1, 1, tzinfo=timezone.utc)
        end = datetime(2024, 1, 31, tzinfo=timezone.utc)
        p1 = prov._cache_key("EUR/USD", "1H", start, end)
        p2 = prov._cache_key("EUR/USD", "1h", start, end)
        assert p1 == p2

    def test_get_candles_uses_cache(self, tmp_path):
        # First call writes cache, second call should hit cache without calling client again
        rows = [{"timestamp": "2024-01-10T00:00:00.000000Z", "open": 1.1, "high": 1.11, "low": 1.09, "close": 1.105, "volume": 0}]
        mock = _mock_client_with_candles(rows)
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=True, client=mock)
        bars1 = prov.get_candles("EUR/USD", "1H", "2024-01-10", "2024-01-10")
        assert len(bars1) == 1
        assert mock.candles.call_count == 1
        # Second provider with same cache dir but no client should hit cache
        prov2 = LseDataProvider(api_key=None, cache_dir=tmp_path, enable_cache=True, client=None)
        # Inject no client but enable fallback to cache
        # Mock the _get_client to return None but cache should be used
        bars2 = prov2.get_candles("EUR/USD", "1H", "2024-01-10", "2024-01-10")
        # Should return from cache, not empty
        assert len(bars2) == 1
        assert bars2[0].close == 1.105

    def test_clear_cache(self, tmp_path):
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=True, client=_mock_client_with_candles([]))
        # Create dummy files
        (tmp_path / "a.json").write_text("[]")
        (tmp_path / "b.parquet").write_text("[]")
        removed = prov.clear_cache()
        assert removed == 2
        assert not (tmp_path / "a.json").exists()


# ---------------------------------------------------------------------------
# Macro alignment
# ---------------------------------------------------------------------------

class TestMacroAlignment:
    def test_align_macro_forward_fill(self, tmp_path):
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=_mock_client_with_candles([]))
        bars = [
            OHLCVBar(timestamp="2024-01-10T00:00:00Z", open=1.1, high=1.11, low=1.09, close=1.1, volume=0),
            OHLCVBar(timestamp="2024-01-15T00:00:00Z", open=1.1, high=1.11, low=1.09, close=1.11, volume=0),
            OHLCVBar(timestamp="2024-01-20T00:00:00Z", open=1.1, high=1.11, low=1.09, close=1.12, volume=0),
            OHLCVBar(timestamp="2024-02-01T00:00:00Z", open=1.1, high=1.11, low=1.09, close=1.13, volume=0),
        ]
        macro = _macro_series_sample()
        aligned = prov.align_macro_to_bars(bars, macro)
        assert len(aligned) == 4
        # 2024-01-10 should get 3.5 (from Jan 1)
        assert aligned[0]["macro_value"] == 3.5
        # 2024-01-15 should get 3.75
        assert aligned[1]["macro_value"] == 3.75
        # 2024-01-20 should still 3.75 (forward fill)
        assert aligned[2]["macro_value"] == 3.75
        # 2024-02-01 should get 4.0
        assert aligned[3]["macro_value"] == 4.0

    def test_align_macro_before_first(self, tmp_path):
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=_mock_client_with_candles([]))
        bars = [OHLCVBar(timestamp="2023-12-01T00:00:00Z", open=1.1, high=1.11, low=1.09, close=1.1, volume=0)]
        macro = _macro_series_sample()
        aligned = prov.align_macro_to_bars(bars, macro)
        assert aligned[0]["macro_value"] is None

    def test_align_macro_empty(self, tmp_path):
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=_mock_client_with_candles([]))
        bars = [OHLCVBar(timestamp="2024-01-10T00:00:00Z", open=1.1, high=1.11, low=1.09, close=1.1, volume=0)]
        aligned = prov.align_macro_to_bars(bars, [])
        assert aligned[0]["macro_value"] is None

    def test_align_macro_empty_bars(self, tmp_path):
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=_mock_client_with_candles([]))
        aligned = prov.align_macro_to_bars([], _macro_series_sample())
        assert aligned == []

    def test_get_macro_series_uses_cache(self, tmp_path):
        # Mock client that returns macro rows
        mock = MagicMock()
        mock.series.return_value = [{"date": "2024-01-01T00:00:00.000000Z", "value": 3.5}]
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=True, client=mock)
        rows1 = prov.get_macro_series("cpi_yoy", "2024-01-01", "2024-01-31")
        assert len(rows1) == 1
        assert mock.series.call_count == 1
        # Second call should hit cache
        mock.series.reset_mock()
        rows2 = prov.get_macro_series("cpi_yoy", "2024-01-01", "2024-01-31")
        assert len(rows2) == 1
        assert mock.series.call_count == 0  # cache hit, no API call


# ---------------------------------------------------------------------------
# Fallback when no API key
# ---------------------------------------------------------------------------

class TestFallbackNoApiKey:
    def test_no_key_returns_empty_without_cache(self, tmp_path):
        prov = LseDataProvider(api_key=None, cache_dir=tmp_path, enable_cache=True, client=None)
        # Ensure no .env key interferes - explicitly no client and empty cache
        prov._client = None
        prov._client_resolved = True
        prov._api_key = None
        bars = prov.get_candles("EUR/USD", "1H", "2024-01-01", "2024-01-02")
        assert bars == []

    def test_no_key_returns_cache_if_exists(self, tmp_path):
        # Pre-populate cache via a provider with key
        rows = [{"timestamp": "2024-01-10T00:00:00.000000Z", "open": 1.1, "high": 1.11, "low": 1.09, "close": 1.105, "volume": 0}]
        mock = _mock_client_with_candles(rows)
        prov_cached = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=True, client=mock)
        bars_cached = prov_cached.get_candles("EUR/USD", "1H", "2024-01-10", "2024-01-10")
        assert len(bars_cached) == 1

        # Now new provider with no key should fallback to cache
        prov_no_key = LseDataProvider(api_key=None, cache_dir=tmp_path, enable_cache=True, client=None)
        prov_no_key._api_key = None
        prov_no_key._client = None
        prov_no_key._client_resolved = True
        bars = prov_no_key.get_candles("EUR/USD", "1H", "2024-01-10", "2024-01-10")
        assert len(bars) == 1
        assert bars[0].close == 1.105

    def test_get_historical_implements_base(self, tmp_path):
        mock = _mock_client_with_candles([
            {"timestamp": "2024-01-01T00:00:00.000000Z", "open": 1.1, "high": 1.11, "low": 1.09, "close": 1.1, "volume": 0}
        ])
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=mock)
        ticks = prov.get_historical("EUR/USD", datetime(2024, 1, 1, tzinfo=timezone.utc), datetime(2024, 1, 2, tzinfo=timezone.utc))
        assert len(ticks) == 1
        assert hasattr(ticks[0], "bid")
        assert hasattr(ticks[0], "ask")

    def test_no_key_macro_returns_empty(self, tmp_path):
        prov = LseDataProvider(api_key=None, cache_dir=tmp_path, enable_cache=True, client=None)
        prov._api_key = None
        prov._client = None
        prov._client_resolved = True
        rows = prov.get_macro_series("cpi_yoy", "2024-01-01", "2024-01-31")
        assert rows == []

    def test_env_fallback(self, tmp_path, monkeypatch):
        monkeypatch.setenv("LSE_API_KEY", "test_env_key_123")
        prov = LseDataProvider(api_key=None, cache_dir=tmp_path, enable_cache=False, client=None)
        # Should have resolved from env
        assert prov._api_key == "test_env_key_123"

# ---------------------------------------------------------------------------
# Timeframe and error handling
# ---------------------------------------------------------------------------

class TestTimeframeAndErrors:
    def test_supported_timeframes(self, tmp_path):
        for tf in ["1m", "5m", "15m", "1H", "4H", "1D"]:
            prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=_mock_client_with_candles([]))
            # Should not raise for supported
            prov.get_candles("EUR/USD", tf, "2024-01-01", "2024-01-02")
        # Unsupported should raise
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=_mock_client_with_candles([]))
        with pytest.raises(ValueError):
            prov.get_candles("EUR/USD", "2H", "2024-01-01", "2024-01-02")

    def test_start_after_end_raises(self, tmp_path):
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=_mock_client_with_candles([]))
        with pytest.raises(ValueError):
            prov.get_candles("EUR/USD", "1H", "2024-01-10", "2024-01-01")

    def test_ohlc_consistency_guard(self, tmp_path):
        # High < Low should be corrected
        rows = [{"timestamp": "2024-01-01T00:00:00.000000Z", "open": 1.1, "high": 1.09, "low": 1.11, "close": 1.1, "volume": 0}]
        mock = _mock_client_with_candles(rows)
        prov = LseDataProvider(api_key="fake", cache_dir=tmp_path, enable_cache=False, client=mock)
        bars = prov.get_candles("EUR/USD", "1H", "2024-01-01", "2024-01-02")
        assert bars[0].high >= bars[0].low
        assert bars[0].high >= max(bars[0].open, bars[0].close)
        assert bars[0].low <= min(bars[0].open, bars[0].close)
