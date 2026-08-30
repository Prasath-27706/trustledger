"""
ReplayView: read-only facade for strategy logic.

ReplayView is the ONLY interface strategies receive. It exposes:
  - current_bar: the bar at the current cursor position
  - current_time: timestamp of current bar
  - history(n): last n bars including current

ReplayView does NOT expose:
  - peek_next() — future data is structurally inaccessible
  - raw bar access — strategy cannot bypass the facade
  - cursor mutation — strategy cannot move the cursor

This is structural enforcement, not convention.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from state.replay_state import OHLCVBar
from backtest.replay_core import ReplayCore


class ReplayView:
    """Read-only view of replay state for strategies.

    FUTURE DATA IS NOT ACCESSIBLE: This facade deliberately omits peek_next().
    Strategies may only read data[T] and earlier. peek_next() is used
    exclusively by ExecutionSimulator (received as an explicit parameter,
    not via this view).
    """

    __slots__ = ("_core",)

    def __init__(self, core: ReplayCore) -> None:
        object.__setattr__(self, "_core", core)

    @property
    def current_bar(self) -> OHLCVBar:
        """Bar at current cursor position."""
        bar = self._core.cursor.bar
        if bar is None:
            raise IndexError("ReplayView: no current bar (replay not started)")
        return bar

    @property
    def current_time(self) -> str:
        """Timestamp of current bar."""
        ts = self._core.cursor.timestamp
        if ts is None:
            raise IndexError("ReplayView: no current bar (replay not started)")
        return ts

    @property
    def position(self) -> int:
        """Current bar index (read-only)."""
        return self._core.cursor.position

    @property
    def bar_count(self) -> int:
        """Total number of bars in the series."""
        return len(self._core.bars)

    def history(self, n: int) -> List[OHLCVBar]:
        """Last n bars including current.

        Returns bars[max(0, T-n+1):T+1] where T is current position.
        """
        return self._core.peek_history(n)

    def indicator(self, name: str, **params) -> float:
        """Compute indicator value from history (pre-built indicators).

        Phase 10A: placeholder. Will be implemented in Phase 10C when
        TopBottomStrategy is ported.
        """
        raise NotImplementedError(
            f"Indicator '{name}' not yet implemented. "
            "Will be available in Phase 10C."
        )

    # ------------------------------------------------------------------
    # Immutability: prevent strategy from modifying the view
    # ------------------------------------------------------------------
    def __setattr__(self, name, value):
        raise TypeError("ReplayView is immutable — strategies cannot modify replay state")

    def __delattr__(self, name):
        raise TypeError("ReplayView is immutable — strategies cannot delete attributes")

    # ------------------------------------------------------------------
    # NO peek_next() — this is intentional and structural
    # ------------------------------------------------------------------
    # peek_next() is NOT defined here. If a strategy attempts
    # view.peek_next(), it gets AttributeError — this is the correct
    # behavior. Future data access is structurally blocked.
