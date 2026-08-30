"""
ReplayCore: deterministic, causally-safe bar-by-bar replay engine.

ReplayCore is the heart of the backtesting engine. It manages:
  - Cursor position (current bar index)
  - Bar-by-bar stepping (step_forward, step_backward, jump_to)
  - peek_next() — INTERNAL ONLY, used by ExecutionSimulator
  - peek_history() — available for indicator computation
  - Position tracking (for future Phase 10B)

peek_next() is intentionally NOT on the public interface.
Strategies receive a ReplayView, not ReplayCore.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional, Tuple

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries


class ReplayCursor:
    """Read-only snapshot of the current replay position."""

    __slots__ = ("_position", "_bar", "_timestamp")

    def __init__(self, position: int, bar: Optional[OHLCVBar],
                 timestamp: Optional[str]) -> None:
        object.__setattr__(self, "_position", position)
        object.__setattr__(self, "_bar", bar)
        object.__setattr__(self, "_timestamp", timestamp)

    @property
    def position(self) -> int:
        return self._position

    @property
    def bar(self) -> Optional[OHLCVBar]:
        return self._bar

    @property
    def timestamp(self) -> Optional[str]:
        return self._timestamp

    def __repr__(self) -> str:
        ts = self._timestamp or "N/A"
        return f"ReplayCursor(pos={self._position}, ts={ts})"


class ReplayCore:
    """Deterministic, causally-safe bar-by-bar replay engine.

    Causality rules enforced here:
      - Cursor advances monotonically via step_forward()
      - peek_next() is INTERNAL ONLY (not on public interface)
      - peek_history(n) returns bars[T-n:T] (past only)
      - No module may access data[T+k] for k>0 except via peek_next()

    Usage:
        core = ReplayCore(bars)
        core.step_forward()  # advance to bar 0
        core.step_forward()  # advance to bar 1
        # core.peek_next()    # INTERNAL — do not use from strategies
        view = ReplayView(core)  # strategies use this
    """

    def __init__(self, bars: BarSeries) -> None:
        self._bars = bars
        self._position: int = -1  # before first bar

    # ------------------------------------------------------------------
    # Cursor (read-only)
    # ------------------------------------------------------------------
    @property
    def cursor(self) -> ReplayCursor:
        """Current replay position (read-only snapshot)."""
        bar = self._bars[self._position] if 0 <= self._position < len(self._bars) else None
        ts = bar.timestamp if bar else None
        return ReplayCursor(self._position, bar, ts)

    @property
    def bars(self) -> BarSeries:
        return self._bars

    @property
    def is_at_start(self) -> bool:
        return self._position == -1

    @property
    def is_at_end(self) -> bool:
        return self._position >= len(self._bars) - 1

    # ------------------------------------------------------------------
    # Stepping
    # ------------------------------------------------------------------
    def step_forward(self) -> Optional[OHLCVBar]:
        """Advance cursor to next bar. Returns bar if successful, None if at end."""
        idx = self._position + 1
        if idx >= len(self._bars):
            return None
        self._position = idx
        return self._bars[idx]

    def step_backward(self) -> Optional[OHLCVBar]:
        """Revert to previous bar. Returns bar if successful, None if at start."""
        idx = self._position - 1
        if idx < -1:
            return None
        self._position = idx
        if idx == -1:
            return None
        return self._bars[idx]

    def jump_to(self, target_idx: int) -> Optional[OHLCVBar]:
        """Jump to specific bar index.

        For large jumps, this is O(n) because we must fully evaluate
        state from the nearest known position. For Phase 10A, we simply
        move the cursor (state rebuild will be added in Phase 10B).
        """
        if target_idx < -1 or target_idx >= len(self._bars):
            raise IndexError(
                f"Target index {target_idx} out of range "
                f"[0, {len(self._bars) - 1}]"
            )
        self._position = target_idx
        if target_idx == -1:
            return None
        return self._bars[target_idx]

    def jump_to_timestamp(self, target: str) -> Optional[OHLCVBar]:
        """Jump to specific timestamp using binary search.

        Finds the bar at or immediately before the target timestamp.
        """
        target_dt = self._parse_timestamp(target)
        idx = self._binary_search(target_dt)
        return self.jump_to(idx)

    # ------------------------------------------------------------------
    # Future data access (INTERNAL ONLY)
    # ------------------------------------------------------------------
    def peek_next(self) -> Optional[OHLCVBar]:
        """Look at next bar WITHOUT advancing cursor.

        INTERNAL ONLY — used by ExecutionSimulator for order fills.
        Strategies must NOT use this method; they receive ReplayView
        which does not expose peek_next().
        """
        idx = self._position + 1
        if 0 <= idx < len(self._bars):
            return self._bars[idx]
        return None

    def peek_history(self, n_bars: int) -> List[OHLCVBar]:
        """Look back at last n bars including current position.

        Returns bars[max(0, T-n+1):T+1] where T is current position.
        """
        if self._position < 0:
            return []
        start = max(0, self._position - n_bars + 1)
        return list(self._bars[start:self._position + 1])

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _binary_search(self, target: datetime) -> int:
        """Find index of bar at or before target datetime.

        Adapted from engine/replay_engine.py _binary_search().
        """
        lo, hi = 0, len(self._bars) - 1
        ans = 0
        while lo <= hi:
            mid = (lo + hi) // 2
            try:
                ts = self._parse_timestamp(self._bars[mid].timestamp)
            except (ValueError, TypeError):
                # Unparseable timestamp — treat as before target
                hi = mid - 1
                continue
            if ts <= target:
                ans = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return ans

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
