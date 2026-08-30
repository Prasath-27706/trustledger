"""
Phase 10A Tests: DataEngine, BarSeries, validation, gap detection.

Tests cover:
  - BarSeries immutability
  - DataEngine CSV loading
  - DataEngine validation (OHLC, duplicates, out-of-order)
  - Gap detection
  - DataValidationReport correctness
"""
from __future__ import annotations

import os
import tempfile
from typing import List

import pytest

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries, DataValidationReport, GapInfo
from backtest.data_engine import DataEngine


# ======================================================================
# Fixtures
# ======================================================================

def _make_bar(timestamp: str, o: float = 1.1000, h: float = 1.1050,
              l: float = 1.0950, c: float = 1.1020, v: float = 100.0) -> OHLCVBar:
    return OHLCVBar(timestamp=timestamp, open=o, high=h, low=l, close=c, volume=v)


def _make_bars(n: int = 10, start_ts: str = "2024-01-01 00:00:00") -> List[OHLCVBar]:
    """Create n bars with 1-hour spacing."""
    bars = []
    for i in range(n):
        ts = f"2024-01-{1 + i // 24:02d} {(i % 24):02d}:00:00"
        bars.append(_make_bar(ts, o=1.1000 + i * 0.0001))
    return bars


@pytest.fixture
def engine():
    return DataEngine(gap_threshold_seconds=7200.0)


@pytest.fixture
def sample_bars():
    return _make_bars(10)


@pytest.fixture
def sample_csv(tmp_path):
    """Create a temporary CSV file with sample bars."""
    filepath = tmp_path / "test_data.csv"
    lines = ["timestamp,open,high,low,close,volume"]
    for i in range(5):
        ts = f"2024-01-01 {i:02d}:00:00"
        o = 1.1000 + i * 0.0001
        lines.append(f"{ts},{o},{o + 0.005},{o - 0.005},{o + 0.002},100")
    filepath.write_text("\n".join(lines))
    return str(filepath)


# ======================================================================
# BarSeries Immutability Tests
# ======================================================================

class TestBarSeriesImmutability:
    """BarSeries must be immutable — structural enforcement."""

    def test_cannot_set_item(self, sample_bars):
        bs = BarSeries.from_list(sample_bars)
        with pytest.raises(TypeError, match="immutable"):
            bs[0] = _make_bar("2099-01-01 00:00:00")

    def test_cannot_delete_item(self, sample_bars):
        bs = BarSeries.from_list(sample_bars)
        with pytest.raises(TypeError, match="immutable"):
            del bs[0]

    def test_cannot_append(self, sample_bars):
        bs = BarSeries.from_list(sample_bars)
        with pytest.raises(TypeError, match="immutable"):
            bs.append(_make_bar("2099-01-01 00:00:00"))

    def test_cannot_set_attribute(self, sample_bars):
        bs = BarSeries.from_list(sample_bars)
        with pytest.raises(TypeError, match="immutable"):
            bs.symbol = "USDJPY"

    def test_tuple_is_frozen(self, sample_bars):
        bs = BarSeries.from_list(sample_bars)
        assert isinstance(bs.bars, tuple)

    def test_read_access_works(self, sample_bars):
        bs = BarSeries.from_list(sample_bars)
        assert len(bs) == 10
        assert bs[0].timestamp == sample_bars[0].timestamp
        assert bs[-1].timestamp == sample_bars[-1].timestamp

    def test_iteration_works(self, sample_bars):
        bs = BarSeries.from_list(sample_bars)
        count = sum(1 for _ in bs)
        assert count == 10

    def test_contains_works(self, sample_bars):
        bs = BarSeries.from_list(sample_bars)
        assert sample_bars[0] in bs
        assert _make_bar("2099-01-01 00:00:00") not in bs

    def test_from_list_creates_immutable(self):
        bars = [_make_bar(f"2024-01-01 {i:02d}:00:00") for i in range(3)]
        bs = BarSeries.from_list(bars)
        with pytest.raises(TypeError):
            bs[0] = bars[0]

    def test_metadata_preserved(self, sample_bars):
        bs = BarSeries.from_list(sample_bars, symbol="USDJPY", timeframe="4H")
        assert bs.symbol == "USDJPY"
        assert bs.timeframe == "4H"

    def test_repr(self, sample_bars):
        bs = BarSeries.from_list(sample_bars)
        r = repr(bs)
        assert "10 bars" in r
        assert "EURUSD" in r


# ======================================================================
# DataEngine CSV Loading Tests
# ======================================================================

class TestDataEngineCSV:
    """DataEngine CSV loading and parsing."""

    def test_load_csv(self, engine, sample_csv):
        bs = engine.load_csv(sample_csv, symbol="EURUSD", timeframe="1H")
        assert len(bs) == 5
        assert bs.symbol == "EURUSD"
        assert bs.timeframe == "1H"

    def test_load_csv_file_not_found(self, engine):
        with pytest.raises(FileNotFoundError):
            engine.load_csv("/nonexistent/file.csv")

    def test_load_csv_missing_columns(self, engine, tmp_path):
        filepath = tmp_path / "bad.csv"
        filepath.write_text("timestamp,open\n2024-01-01,1.1\n")
        with pytest.raises(ValueError, match="missing required columns"):
            engine.load_csv(str(filepath))

    def test_load_csv_empty_file(self, engine, tmp_path):
        filepath = tmp_path / "empty.csv"
        filepath.write_text("timestamp,open,high,low,close,volume\n")
        bs = engine.load_csv(str(filepath))
        assert len(bs) == 0

    def test_load_csv_with_missing_volume(self, engine, tmp_path):
        filepath = tmp_path / "no_vol.csv"
        lines = ["timestamp,open,high,low,close"]
        for i in range(3):
            ts = f"2024-01-01 {i:02d}:00:00"
            lines.append(f"{ts},1.1000,1.1050,1.0950,1.1020")
        filepath.write_text("\n".join(lines))
        bs = engine.load_csv(str(filepath))
        assert len(bs) == 3
        assert bs[0].volume == 100.0  # default


# ======================================================================
# DataEngine Validation Tests
# ======================================================================

class TestDataEngineValidation:
    """DataEngine validation pipeline."""

    def test_valid_data(self, engine, sample_bars):
        bs = engine.load_bars(sample_bars)
        assert bs.validation is not None
        assert bs.validation.is_valid
        assert bs.validation.total_bars == 10
        assert bs.validation.duplicates_removed == 0
        assert bs.validation.ohlc_violations == 0

    def test_duplicates_removed(self, engine):
        bars = [
            _make_bar("2024-01-01 00:00:00"),
            _make_bar("2024-01-01 00:00:00"),  # duplicate
            _make_bar("2024-01-01 01:00:00"),
        ]
        bs = engine.load_bars(bars)
        assert len(bs) == 2
        assert bs.validation.duplicates_removed == 1

    def test_out_of_order_sorted(self, engine):
        bars = [
            _make_bar("2024-01-01 02:00:00"),
            _make_bar("2024-01-01 00:00:00"),
            _make_bar("2024-01-01 01:00:00"),
        ]
        bs = engine.load_bars(bars)
        assert len(bs) == 3
        # After cleaning, should be sorted
        assert bs[0].timestamp == "2024-01-01 00:00:00"
        assert bs[1].timestamp == "2024-01-01 01:00:00"
        assert bs[2].timestamp == "2024-01-01 02:00:00"

    def test_ohlc_violation_high_below_low(self, engine):
        bars = [
            _make_bar("2024-01-01 00:00:00", h=1.0900, l=1.1000),  # high < low
        ]
        bs = engine.load_bars(bars)
        assert not bs.validation.is_valid
        assert bs.validation.ohlc_violations >= 1

    def test_ohlc_violation_open_outside_range(self, engine):
        bars = [
            _make_bar("2024-01-01 00:00:00", o=1.2000, h=1.1050, l=1.0950),
        ]
        bs = engine.load_bars(bars)
        assert not bs.validation.is_valid
        assert bs.validation.ohlc_violations >= 1

    def test_empty_data_valid(self, engine):
        bs = engine.load_bars([])
        assert len(bs) == 0
        assert bs.validation.is_valid


# ======================================================================
# Gap Detection Tests
# ======================================================================

class TestDataEngineGaps:
    """Gap detection between consecutive bars."""

    def test_no_gaps(self, engine):
        bars = [_make_bar(f"2024-01-01 {i:02d}:00:00") for i in range(5)]
        bs = engine.load_bars(bars)
        assert len(bs.validation.gaps) == 0

    def test_single_gap(self, engine):
        bars = [
            _make_bar("2024-01-01 00:00:00"),
            _make_bar("2024-01-01 01:00:00"),
            _make_bar("2024-01-01 05:00:00"),  # 4-hour gap
            _make_bar("2024-01-01 06:00:00"),
        ]
        bs = engine.load_bars(bars)
        assert len(bs.validation.gaps) == 1
        gap = bs.validation.gaps[0]
        assert gap.gap_start_idx == 1
        assert gap.gap_end_idx == 2
        assert gap.gap_seconds == 4 * 3600

    def test_multiple_gaps(self, engine):
        bars = [
            _make_bar("2024-01-01 00:00:00"),
            _make_bar("2024-01-01 05:00:00"),  # 5h gap
            _make_bar("2024-01-01 10:00:00"),  # 5h gap
        ]
        bs = engine.load_bars(bars)
        assert len(bs.validation.gaps) == 2

    def test_gap_below_threshold(self, engine):
        bars = [
            _make_bar("2024-01-01 00:00:00"),
            _make_bar("2024-01-01 00:03:00"),  # 3 minutes, below 120s threshold
        ]
        bs = engine.load_bars(bars)
        assert len(bs.validation.gaps) == 0

    def test_session_boundary_detection(self, engine):
        bars = [
            _make_bar("2024-01-01 00:00:00"),
            _make_bar("2024-01-01 16:00:00"),  # 16h gap = session boundary
        ]
        bs = engine.load_bars(bars)
        assert len(bs.validation.gaps) == 1
        assert bs.validation.gaps[0].is_session_boundary

    def test_weekend_gap(self, engine):
        bars = [
            _make_bar("2024-01-05 23:00:00"),
            _make_bar("2024-01-08 00:00:00"),  # ~51h gap
        ]
        bs = engine.load_bars(bars)
        assert len(bs.validation.gaps) == 1
        assert bs.validation.gaps[0].is_session_boundary


# ======================================================================
# DataEngine with Real CSV Data
# ======================================================================

class TestDataEngineRealData:
    """Test with actual multi_tf CSV data if available."""

    @pytest.mark.skipif(
        not os.path.exists("data/multi_tf/EURUSD_1H.csv"),
        reason="Real data file not available"
    )
    def test_load_real_1h_data(self, engine):
        bs = engine.load_csv("data/multi_tf/EURUSD_1H.csv", symbol="EURUSD", timeframe="1H")
        assert len(bs) > 1000
        # Real data may have minor OHLC violations — just verify it loads
        assert bs.validation is not None
        assert bs.validation.total_bars > 1000
