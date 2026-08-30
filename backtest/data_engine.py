"""
DataEngine: load, validate, and serve bar data for backtesting.

Responsibilities:
  - Load CSV/Parquet files into BarSeries
  - Detect and report gaps (>120s between consecutive bars)
  - Validate OHLC consistency (high >= low, open/close within [low, high])
  - Remove duplicates and out-of-order bars
  - Produce immutable BarSeries for replay
"""
from __future__ import annotations

import csv
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries, DataValidationReport, GapInfo


class DataEngine:
    """Load, validate, and serve bar data for backtesting.

    DataEngine is stateless after construction — all methods are pure
    functions that transform input data into validated BarSeries.
    """

    def __init__(self, gap_threshold_seconds: float = 120.0) -> None:
        self._gap_threshold = gap_threshold_seconds

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def load_csv(self, filepath: str, symbol: str = "EURUSD",
                 timeframe: str = "1H") -> BarSeries:
        """Load bars from a CSV file.

        Expected CSV columns: timestamp, open, high, low, close, volume
        (header row required; case-insensitive column names).
        """
        filepath = os.path.abspath(filepath)
        if not os.path.isfile(filepath):
            raise FileNotFoundError(f"Data file not found: {filepath}")

        bars = self._parse_csv(filepath)
        return self._validate_and_wrap(bars, symbol, timeframe)

    def load_bars(self, bars: List[OHLCVBar], symbol: str = "EURUSD",
                  timeframe: str = "1H") -> BarSeries:
        """Load bars from a list of OHLCVBar objects (for testing)."""
        return self._validate_and_wrap(list(bars), symbol, timeframe)

    # ------------------------------------------------------------------
    # CSV parsing
    # ------------------------------------------------------------------
    def _parse_csv(self, filepath: str) -> List[OHLCVBar]:
        """Parse CSV file into list of OHLCVBar."""
        bars: List[OHLCVBar] = []
        parse_failures = 0

        with open(filepath, "r", newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None:
                raise ValueError(f"CSV file has no header row: {filepath}")

            # Normalize column names
            col_map = {c.strip().lower(): c for c in reader.fieldnames}

            required = {"timestamp", "open", "high", "low", "close"}
            missing = required - set(col_map.keys())
            if missing:
                raise ValueError(
                    f"CSV missing required columns: {missing}. "
                    f"Found columns: {list(reader.fieldnames)}"
                )

            ts_col = col_map["timestamp"]
            o_col = col_map["open"]
            h_col = col_map["high"]
            l_col = col_map["low"]
            c_col = col_map["close"]
            v_col = col_map.get("volume")

            for row_num, row in enumerate(reader, start=2):
                try:
                    ts = row[ts_col].strip()
                    o = float(row[o_col])
                    h = float(row[h_col])
                    l = float(row[l_col])
                    c = float(row[c_col])
                    v = float(row[v_col]) if v_col and row.get(v_col, "").strip() else 100.0

                    bars.append(OHLCVBar(
                        timestamp=ts, open=o, high=h, low=l, close=c, volume=v
                    ))
                except (ValueError, KeyError):
                    parse_failures += 1
                    continue

        return bars

    # ------------------------------------------------------------------
    # Validation pipeline
    # ------------------------------------------------------------------
    def _validate_and_wrap(self, bars: List[OHLCVBar], symbol: str,
                           timeframe: str) -> BarSeries:
        """Run full validation pipeline and return BarSeries."""
        report = self._validate(bars)
        cleaned = self._clean(bars, report)
        return BarSeries.from_list(cleaned, symbol=symbol, timeframe=timeframe,
                                   validation=report)

    def _validate(self, bars: List[OHLCVBar]) -> DataValidationReport:
        """Validate bars without modifying them. Returns report."""
        if not bars:
            return DataValidationReport(
                total_bars=0, duplicates_removed=0, out_of_order_removed=0,
                gaps=[], ohlc_violations=0, timestamp_parse_failures=0,
                is_valid=True,
            )

        # Check for duplicates
        seen = set()
        duplicates = 0
        for bar in bars:
            key = (bar.timestamp, bar.open, bar.high, bar.low, bar.close)
            if key in seen:
                duplicates += 1
            seen.add(key)

        # Check for out-of-order
        out_of_order = 0
        for i in range(1, len(bars)):
            if bars[i].timestamp <= bars[i - 1].timestamp:
                out_of_order += 1

        # Detect gaps
        gaps = self._detect_gaps(bars)

        # OHLC violations
        ohlc_violations = 0
        for bar in bars:
            if bar.high < bar.low:
                ohlc_violations += 1
            if bar.open < bar.low or bar.open > bar.high:
                ohlc_violations += 1
            if bar.close < bar.low or bar.close > bar.high:
                ohlc_violations += 1

        is_valid = (duplicates == 0 and out_of_order == 0 and
                    ohlc_violations == 0)

        return DataValidationReport(
            total_bars=len(bars),
            duplicates_removed=duplicates,
            out_of_order_removed=out_of_order,
            gaps=gaps,
            ohlc_violations=ohlc_violations,
            timestamp_parse_failures=0,
            is_valid=is_valid,
        )

    def _detect_gaps(self, bars: List[OHLCVBar]) -> List[GapInfo]:
        """Detect gaps exceeding threshold between consecutive bars."""
        gaps: List[GapInfo] = []
        for i in range(1, len(bars)):
            try:
                t_prev = self._parse_timestamp(bars[i - 1].timestamp)
                t_curr = self._parse_timestamp(bars[i].timestamp)
                diff_seconds = (t_curr - t_prev).total_seconds()

                if diff_seconds > self._gap_threshold:
                    gaps.append(GapInfo(
                        gap_start_idx=i - 1,
                        gap_end_idx=i,
                        gap_start_time=bars[i - 1].timestamp,
                        gap_end_time=bars[i].timestamp,
                        gap_seconds=diff_seconds,
                        is_session_boundary=self._is_session_boundary(diff_seconds),
                    ))
            except (ValueError, TypeError):
                continue

        return gaps

    def _is_session_boundary(self, gap_seconds: float) -> bool:
        """Heuristic: gap aligns with known forex session boundary."""
        # Weekend gaps (~60h), daily rollover (~12-16h), holiday gaps
        hourly_multiples = [12, 16, 24, 48, 60, 72]
        for h in hourly_multiples:
            if abs(gap_seconds - h * 3600) <= 3600:  # within ±1 hour
                return True
        return False

    def _clean(self, bars: List[OHLCVBar],
               report: DataValidationReport) -> List[OHLCVBar]:
        """Remove duplicates and out-of-order bars."""
        if not report.duplicates_removed and not report.out_of_order_removed:
            return bars  # no cleaning needed

        # Deduplicate
        seen = set()
        cleaned = []
        for bar in bars:
            key = (bar.timestamp, bar.open, bar.high, bar.low, bar.close)
            if key not in seen:
                seen.add(key)
                cleaned.append(bar)

        # Sort by timestamp
        cleaned.sort(key=lambda b: b.timestamp)

        return cleaned

    @staticmethod
    def _parse_timestamp(ts: str) -> datetime:
        """Parse timestamp string to datetime."""
        try:
            return datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            try:
                return datetime.fromisoformat(ts.replace(" ", "T"))
            except ValueError:
                return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
