"""
Step 2 — ReplayState: the single source of truth for replay/algo state.

Per BACKTESTING_ENGINE_BUILD_PLAN.md (Steps 1-2):
  - One state object, one owner. price, cursor, regime, and uncertainty live
    here and ONLY here. No component may compute, cache, or store its own copy.
  - Every mutation goes through `update(**fields)`, which bumps `version` and
    broadcasts to every subscriber. UI components subscribe to this object and
    re-render off `version` — they never read from a separate variable.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Literal, Optional

Mode = Literal["manual_backtest", "manual_replay", "algo_backtest", "live"]


@dataclass
class OHLCVBar:
    """Canonical OHLCV bar used by the shared replay core."""
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 100.0
    symbol: str = "EURUSD.m"
    gap: bool = False


class ReplayState:
    """
    Single source of truth for every replay/algo-backtest session.

    Subscribers are notified on every `update()` call. The `version` counter
    increments monotonically so the UI can cheaply detect changes.
    """

    def __init__(
        self,
        instrument: str,
        mode: Mode = "manual_replay",
        playback_speed_ms: int = 1000,
    ) -> None:
        self.instrument: str = instrument
        self.current_bar_index: int = -1
        self.current_bar: Optional[OHLCVBar] = None
        self.regime: Optional[str] = None            # written ONLY by the classifier
        self.uncertainty: Optional[float] = None     # written ONLY by the calibration engine
        self.m_t: Optional[float] = None             # Guardian self-awareness vector magnitude
        self.gate_approved: Optional[bool] = None
        self.is_playing: bool = False
        self.playback_speed_ms: int = playback_speed_ms
        self.mode: Mode = mode
        self.version: int = 0
        self._subscribers: List[Callable[[ReplayState], None]] = []
        self._created_at: float = time.time()

    # ------------------------------------------------------------------
    # Subscriber API
    # ------------------------------------------------------------------
    def subscribe(self, callback: Callable[[ReplayState], None]) -> None:
        """Register a subscriber; called with self on every update()."""
        if callback not in self._subscribers:
            self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[ReplayState], None]) -> None:
        if callback in self._subscribers:
            self._subscribers.remove(callback)

    # ------------------------------------------------------------------
    # Single mutation path
    # ------------------------------------------------------------------
    def update(self, **fields: Any) -> None:
        """
        The ONLY sanctioned way to change state. Assigns the given fields,
        bumps version, and notifies subscribers. Unknown fields are rejected so
        a typo can't silently introduce a second, competing source of truth.
        """
        allowed = {
            "current_bar_index", "current_bar", "regime", "uncertainty", "m_t",
            "gate_approved", "is_playing", "playback_speed_ms", "mode",
        }
        for key, value in fields.items():
            if key not in allowed:
                raise AttributeError(
                    f"ReplayState has no field '{key}'. All state mutations must "
                    f"go through update() with a known field."
                )
            setattr(self, key, value)

        self.version += 1
        for cb in self._subscribers:
            try:
                cb(self)
            except Exception:  # a subscriber must never break the engine
                pass

    # ------------------------------------------------------------------
    # Convenience accessors (read-only — safe for UI to consume)
    # ------------------------------------------------------------------
    def snapshot(self) -> Dict[str, Any]:
        """JSON-safe view of the state for API/UI consumption."""
        return {
            "instrument": self.instrument,
            "bar_index": self.current_bar_index,
            "total_bars": None,  # data length is owned by the engine, not state
            "current_timestamp": self.current_bar.timestamp if self.current_bar else None,
            "current_price": self.current_bar.close if self.current_bar else None,
            "regime": self.regime,
            "uncertainty": self.uncertainty,
            "m_t": self.m_t,
            "gate_approved": self.gate_approved,
            "is_playing": self.is_playing,
            "playback_speed_ms": self.playback_speed_ms,
            "mode": self.mode,
            "version": self.version,
        }
