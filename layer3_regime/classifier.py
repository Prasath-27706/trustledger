"""
Layer 3 — Regime Classifier
SRS refs: FR-4

HMM/clustering-based trending / ranging / high-volatility classification.
Kept deliberately simple here (a placeholder rule) — replace the `classify`
body with a real HMM (hmmlearn) or clustering model trained on ATR/ADX/
realised-volatility features, per capstone report Section 8.1.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


class Regime(str, Enum):
    TRENDING = "trending"
    RANGING = "ranging"
    HIGH_VOLATILITY = "high_volatility"


@dataclass
class RegimeFeatures:
    atr: float
    adx: float
    realised_volatility: float
    log_return: float = 0.0
    volume_ratio: float = 1.0


class RegimeClassifier:
    """
    Incremental, stateful regime classifier used by the shared ReplayEngine
    (BACKTESTING_ENGINE_BUILD_PLAN.md Step 4). Maintains a rolling window of
    bars and classifies the newest bar WITHOUT recomputing from bar 0.

    update_incremental(bar)   -> Regime   (appends bar, classifies, stores)
    rebuild_up_to(bars)       -> Regime   (full reset, then catch-up replay)
    current_regime()          -> Optional[Regime]
    """

    WINDOW: int = 60

    def __init__(self) -> None:
        self._history: List = []
        self._current: Optional[Regime] = None
        self._regime_sequence: List[Regime] = []

    def classify(self, features: RegimeFeatures) -> Regime:
        if features.realised_volatility > 0.02:      # placeholder threshold
            return Regime.HIGH_VOLATILITY
        if features.adx > 25:                          # placeholder threshold
            return Regime.TRENDING
        return Regime.RANGING

    # -- incremental API (single update path for the replay engine) --------

    def _features_for(self, bar) -> RegimeFeatures:
        """Derive a RegimeFeatures vector from the current rolling window."""
        closes = [b.close for b in self._history if b.close is not None]
        n = len(closes)
        if n < 2:
            return RegimeFeatures(atr=0.0, adx=0.0, realised_volatility=0.0)

        import math
        highs = [b.high for b in self._history]
        lows = [b.low for b in self._history]

        # ATR (Wilder-style rolling, on last 14)
        trs = []
        prev_close = closes[0]
        for i in range(1, n):
            h, l, pc = highs[i], lows[i], prev_close
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
            prev_close = closes[i]
        atr = sum(trs[-14:]) / min(14, len(trs)) if trs else 0.0

        # Realised vol: std of log returns over last 20
        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, n)]
        rv = 0.0
        if len(rets) >= 2:
            window = rets[-20:]
            mean = sum(window) / len(window)
            rv = math.sqrt(sum((r - mean) ** 2 for r in window) / len(window))

        # ADX placeholder: mean absolute directional slope over last 14
        adx = 0.0
        if len(rets) >= 2:
            window = rets[-14:]
            adx = abs(sum(window) / len(window)) * 1e4 * 50  # heuristic scale

        return RegimeFeatures(
            atr=atr, adx=adx, realised_volatility=rv,
            log_return=rets[-1] if rets else 0.0,
            volume_ratio=getattr(bar, "volume", 100.0) / 100.0,
        )

    def update_incremental(self, bar) -> Regime:
        self._history.append(bar)
        if len(self._history) > self.WINDOW:
            self._history = self._history[-self.WINDOW:]
        self._current = self.classify(self._features_for(bar))
        self._regime_sequence.append(self._current)
        return self._current

    def rebuild_up_to(self, bars) -> Regime:
        """Full reset then catch-up. Used ONLY by ReplayEngine.jump_to()."""
        self._history = []
        self._current = None
        self._regime_sequence = []
        for b in bars:
            self.update_incremental(b)
        return self._current

    def current_regime(self) -> Optional[Regime]:
        return self._current

    def regime_sequence(self) -> List[Regime]:
        """Per-bar regime history (filled by update/rebuild). For engine rebuilds."""
        return list(self._regime_sequence)
