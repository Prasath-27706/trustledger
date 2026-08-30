"""
BarSeries: immutable, validated bar sequence for backtesting.

BarSeries is the core data structure that enforces immutability.
Once created, it cannot be modified — this is a structural guarantee,
not a convention.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import FrozenSet, List, Optional, Tuple

from state.replay_state import OHLCVBar


@dataclass(frozen=True)
class GapInfo:
    """Metadata about a detected gap between consecutive bars."""
    gap_start_idx: int          # index of bar before gap
    gap_end_idx: int            # index of bar after gap
    gap_start_time: str         # timestamp of bar before gap
    gap_end_time: str           # timestamp of bar after gap
    gap_seconds: float          # duration in seconds
    is_session_boundary: bool   # True if gap aligns with known session boundary


@dataclass(frozen=True)
class DataValidationReport:
    """Report from DataEngine validation pass."""
    total_bars: int
    duplicates_removed: int
    out_of_order_removed: int
    gaps: List[GapInfo]
    ohlc_violations: int        # bars where high < low or open outside [low, high]
    timestamp_parse_failures: int
    is_valid: bool              # True if no critical issues


class BarSeries:
    """Immutable, validated sequence of OHLCV bars.

    Thread-safe and causally clean: once created, the bar data cannot be
    modified. Strategies, indicators, and predictions all read from this
    shared, frozen sequence.

    BarSeries is NOT a frozen dataclass (which would deep-copy on construction
    for large datasets). Instead, it wraps a tuple and raises TypeError on
    any mutation attempt.
    """

    __slots__ = ("_bars", "_symbol", "_timeframe", "_validation")

    def __init__(self, bars: Tuple[OHLCVBar, ...], symbol: str = "EURUSD",
                 timeframe: str = "1H",
                 validation: Optional[DataValidationReport] = None) -> None:
        object.__setattr__(self, "_bars", bars)
        object.__setattr__(self, "_symbol", symbol)
        object.__setattr__(self, "_timeframe", timeframe)
        object.__setattr__(self, "_validation", validation)

    # ------------------------------------------------------------------
    # Read-only accessors
    # ------------------------------------------------------------------
    @property
    def bars(self) -> Tuple[OHLCVBar, ...]:
        return self._bars

    @property
    def symbol(self) -> str:
        return self._symbol

    @property
    def timeframe(self) -> str:
        return self._timeframe

    @property
    def validation(self) -> Optional[DataValidationReport]:
        return self._validation

    def __len__(self) -> int:
        return len(self._bars)

    def __getitem__(self, idx: int) -> OHLCVBar:
        return self._bars[idx]

    def __iter__(self):
        return iter(self._bars)

    def __contains__(self, item: OHLCVBar) -> bool:
        return item in self._bars

    def index(self, bar: OHLCVBar) -> int:
        """Return index of bar in the series. Raises ValueError if not found."""
        return self._bars.index(bar)

    def __repr__(self) -> str:
        n = len(self._bars)
        start = self._bars[0].timestamp if n > 0 else "N/A"
        end = self._bars[-1].timestamp if n > 0 else "N/A"
        return f"BarSeries({n} bars, {self._symbol} {self._timeframe}, {start}→{end})"

    # ------------------------------------------------------------------
    # Immutability enforcement
    # ------------------------------------------------------------------
    def __setitem__(self, idx, value):
        raise TypeError("BarSeries is immutable — cannot modify bars after creation")

    def __delitem__(self, idx):
        raise TypeError("BarSeries is immutable — cannot delete bars after creation")

    def append(self, bar):
        raise TypeError("BarSeries is immutable — cannot append bars after creation")

    def __setattr__(self, name, value):
        raise TypeError("BarSeries is immutable — cannot set attributes after creation")

    # ------------------------------------------------------------------
    # Factory: create from list (converts to tuple)
    # ------------------------------------------------------------------
    @classmethod
    def from_list(cls, bars: List[OHLCVBar], symbol: str = "EURUSD",
                  timeframe: str = "1H",
                  validation: Optional[DataValidationReport] = None) -> "BarSeries":
        return cls(tuple(bars), symbol=symbol, timeframe=timeframe,
                   validation=validation)
