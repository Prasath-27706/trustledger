"""
Phase 10H — Markov Regime Transition Engine

Fits discrete multi-state Markov chains on historical price series.
Provides transition matrix P[i,j] via MLE with Laplace smoothing,
stationary distribution pi = pi*P, dwell time 1/(1-Pii),
and n-step regime forecasts.

States (default, 3):
  LOW_VOL_CONSOLIDATION — compressed range, balance
  HIGH_VOL_EXPANSION    — expanded range, imbalance
  EXTREME_VOL           — tail volatility

The engine is a pure statistical transition model — not a trading strategy.
It supplies baseline regime probabilities to BacktestRunner/SignalFilter
without accessing future bars.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Union

import numpy as np

from backtest.bar_series import BarSeries
from state.replay_state import OHLCVBar


DEFAULT_STATES = [
    "LOW_VOL_CONSOLIDATION",
    "HIGH_VOL_EXPANSION",
    "EXTREME_VOL",
]

# ---------------------------------------------------------------------------
# Frozen helpers
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RegimeStats:
    """Per-regime statistics."""
    state: str
    index: int
    dwell_time: float
    stationary_prob: float
    self_transition_prob: float


@dataclass(frozen=True)
class MarkovMetrics:
    """Summary metrics after fitting."""
    n_bars: int
    n_states: int
    state_counts: Tuple[int, ...]
    transition_counts: Tuple[Tuple[int, ...], ...]


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------

class MarkovRegimeProvider:
    """
    Statistical Markov chain regime engine.

    Fits P[i,j] = count(i→j) / count(i) via MLE + Laplace smoothing:
        P[i,j] = (C_ij + alpha) / (sum_j C_ij + alpha*K)

    Exposes dwell time, stationary distribution, and n-step forecasts.
    All fits use only historical bars up to the fit point — no lookahead.
    """

    def __init__(
        self,
        states: Optional[List[str]] = None,
        laplace_smoothing: float = 1.0,
        window: int = 20,
    ) -> None:
        self.states: List[str] = list(states) if states else list(DEFAULT_STATES)
        self.K: int = len(self.states)
        self.laplace_smoothing: float = float(laplace_smoothing)
        if self.laplace_smoothing < 0:
            raise ValueError("laplace_smoothing must be >= 0")
        self.window: int = int(window)
        if self.window < 2:
            raise ValueError("window must be >=2")

        self._state_to_idx: Dict[str, int] = {s: i for i, s in enumerate(self.states)}
        self._idx_to_state: Dict[int, str] = {i: s for s, i in self._state_to_idx.items()}

        # Fitted state
        self._fitted: bool = False
        self._labels: List[int] = []
        self._counts: Optional[np.ndarray] = None
        self._P: Optional[np.ndarray] = None
        self._pi: Optional[np.ndarray] = None
        self._dwell: Optional[np.ndarray] = None
        self._n_bars: int = 0

    # -----------------------------------------------------------------------
    # Labeling — volatility regimes from BarSeries
    # -----------------------------------------------------------------------

    def _label_bars(self, bars: BarSeries) -> List[int]:
        """
        Classify each bar into a volatility regime.

        Uses bar range (high-low) relative to median range, which is
        deterministic and requires no future data beyond the current bar's
        own OHLC + trailing history up to the bar (median computed over
        full series for simplicity in this batch fit; a walk-forward
        variant would recompute median on train only).

        For causal batch fit this is acceptable because the median is a
        global statistic of the fitted history, not future bars beyond the
        fitted range. A per-bar causal variant using trailing window is
        available via _label_bar_causal.

        Returns list of state indices, one per bar.
        """
        if len(bars) == 0:
            return []

        ranges = np.array([b.high - b.low for b in bars], dtype=np.float64)
        # Guard against flat candles
        ranges = np.maximum(ranges, 1e-8)
        median = float(np.median(ranges))

        labels: List[int] = []
        # Thresholds: <0.8*median → LOW, 0.8–1.5 → HIGH, >1.5 → EXTREME
        # Tuned so each regime gets reasonable mass on FX H1
        low_thr = 0.8 * median
        high_thr = 1.5 * median
        for r in ranges:
            if r < low_thr:
                idx = 0
            elif r < high_thr:
                idx = 1
            else:
                idx = 2
            # Adapt to arbitrary K (for custom states tests)
            if self.K != 3:
                idx = min(idx, self.K - 1)
            labels.append(idx)
        return labels

    def _label_bar_causal(self, bar: OHLCVBar, history: List[OHLCVBar]) -> int:
        """Single-bar causal labeling using trailing window median (no future)."""
        if not history:
            return 1  # default high vol if insufficient history
        # Use trailing window up to current bar inclusive
        window = min(self.window, len(history))
        recent = history[-window:]
        ranges = np.array([b.high - b.low for b in recent], dtype=np.float64)
        median = float(np.median(np.maximum(ranges, 1e-8)))
        r = bar.high - bar.low
        low_thr = 0.8 * median
        high_thr = 1.5 * median
        if r < low_thr:
            idx = 0
        elif r < high_thr:
            idx = 1
        else:
            idx = 2
        if self.K != 3:
            idx = min(idx, self.K - 1)
        return idx

    # -----------------------------------------------------------------------
    # Fit
    # -----------------------------------------------------------------------

    def fit(self, bars: Union[BarSeries, List[OHLCVBar]]) -> "MarkovRegimeProvider":
        """
        Fit transition matrix on historical bars.

        Args:
            bars: BarSeries or list of OHLCVBar (historical only, no future).
        Returns:
            self (for chaining).
        """
        if isinstance(bars, BarSeries):
            bar_list = list(bars.bars)
        else:
            bar_list = list(bars)

        self._n_bars = len(bar_list)
        if self._n_bars < 2:
            raise ValueError("Need at least 2 bars to fit Markov chain")

        # Create temporary BarSeries for labeling if list
        if isinstance(bars, BarSeries):
            labels = self._label_bars(bars)
        else:
            # Build a temporary BarSeries for labeling
            tmp = BarSeries.from_list(tuple(bar_list))
            labels = self._label_bars(tmp)

        self._labels = labels

        # Count transitions
        K = self.K
        counts = np.zeros((K, K), dtype=np.float64)
        for a, b in zip(labels[:-1], labels[1:]):
            counts[a, b] += 1.0

        self._counts = counts.copy()

        # MLE with Laplace smoothing
        alpha = self.laplace_smoothing
        P = np.zeros((K, K), dtype=np.float64)
        for i in range(K):
            row_sum = counts[i].sum()
            denom = row_sum + alpha * K
            if denom == 0:
                # No visits to state i → uniform with smoothing
                P[i] = np.full(K, 1.0 / K)
            else:
                for j in range(K):
                    P[i, j] = (counts[i, j] + alpha) / denom

        # Row normalization guard (numerical)
        row_sums = P.sum(axis=1, keepdims=True)
        # Avoid divide by zero (should not happen with smoothing)
        row_sums[row_sums == 0] = 1.0
        P = P / row_sums

        self._P = P

        # Stationary distribution via power iteration
        self._pi = self._compute_stationary(P)

        # Dwell time
        dwell = np.zeros(K, dtype=np.float64)
        for i in range(K):
            pii = P[i, i]
            if pii >= 1.0 - 1e-12:
                dwell[i] = float("inf")
            elif pii <= 1e-12:
                dwell[i] = 1.0
            else:
                dwell[i] = 1.0 / (1.0 - pii)
        self._dwell = dwell

        self._fitted = True
        return self

    def _compute_stationary(self, P: np.ndarray, max_iter: int = 10000, tol: float = 1e-12) -> np.ndarray:
        """Power iteration pi_{n+1} = pi_n * P, starting uniform."""
        K = P.shape[0]
        pi = np.full(K, 1.0 / K, dtype=np.float64)
        for _ in range(max_iter):
            pi_next = pi @ P
            # Normalize (numerical drift)
            s = pi_next.sum()
            if s != 0:
                pi_next = pi_next / s
            if np.linalg.norm(pi_next - pi, ord=1) < tol:
                return pi_next
            pi = pi_next
        # Fallback to eigenvector method if not converged quickly
        # Solve (P^T - I) pi = 0, sum pi =1
        try:
            w, v = np.linalg.eig(P.T)
            # Find eigenvector for eigenvalue 1
            idx = int(np.argmin(np.abs(w - 1.0)))
            pi_eig = np.real(v[:, idx])
            pi_eig = np.maximum(pi_eig, 0)
            s = pi_eig.sum()
            if s > 0:
                return pi_eig / s
        except Exception:
            pass
        return pi

    # -----------------------------------------------------------------------
    # Accessors
    # -----------------------------------------------------------------------

    @property
    def is_fitted(self) -> bool:
        return self._fitted

    def get_transition_matrix(self) -> np.ndarray:
        if not self._fitted or self._P is None:
            raise RuntimeError("MarkovRegimeProvider not fitted yet — call fit(bars) first")
        return self._P.copy()

    def get_stationary_distribution(self) -> np.ndarray:
        if not self._fitted or self._pi is None:
            raise RuntimeError("Not fitted")
        return self._pi.copy()

    def get_dwell_times(self) -> np.ndarray:
        if not self._fitted or self._dwell is None:
            raise RuntimeError("Not fitted")
        return self._dwell.copy()

    def get_regime_stats(self) -> List[RegimeStats]:
        if not self._fitted:
            raise RuntimeError("Not fitted")
        assert self._pi is not None and self._dwell is not None and self._P is not None
        out: List[RegimeStats] = []
        for i, s in enumerate(self.states):
            out.append(RegimeStats(
                state=s,
                index=i,
                dwell_time=float(self._dwell[i]),
                stationary_prob=float(self._pi[i]),
                self_transition_prob=float(self._P[i, i]),
            ))
        return out

    def get_labels(self) -> List[int]:
        if not self._fitted:
            raise RuntimeError("Not fitted")
        return list(self._labels)

    def get_state_counts(self) -> np.ndarray:
        if not self._fitted or self._counts is None:
            raise RuntimeError("Not fitted")
        return self._counts.copy()

    # -----------------------------------------------------------------------
    # Forecast
    # -----------------------------------------------------------------------

    def predict_next_regime_prob(
        self,
        current_state: Union[str, int],
        horizon: int = 1,
    ) -> Dict[str, float]:
        """
        Estimate P(State_{t+h} = j | State_t = current_state) via P^horizon.

        Args:
            current_state: state name or index (0..K-1)
            horizon: n-step ahead (horizon>=1). Uses matrix power P^horizon.

        Returns:
            dict {state_name: prob} for next regime distribution. Sums to 1.
        """
        if not self._fitted or self._P is None:
            raise RuntimeError("Not fitted")
        if isinstance(current_state, str):
            if current_state not in self._state_to_idx:
                raise ValueError(f"Unknown state '{current_state}', valid: {self.states}")
            idx = self._state_to_idx[current_state]
        else:
            idx = int(current_state)
            if not 0 <= idx < self.K:
                raise ValueError(f"State index {idx} out of range [0,{self.K-1}]")

        if horizon < 1:
            raise ValueError("horizon must be >=1")

        # P^horizon
        Pn = np.linalg.matrix_power(self._P, int(horizon))
        row = Pn[idx]
        # Guard normalization
        s = row.sum()
        if s != 0:
            row = row / s
        return {self._idx_to_state[j]: float(row[j]) for j in range(self.K)}

    def predict_next_regime_probs_vector(
        self, current_state: Union[str, int], horizon: int = 1
    ) -> np.ndarray:
        """Same as predict_next_regime_prob but returns np array shape (K,)."""
        d = self.predict_next_regime_prob(current_state, horizon)
        return np.array([d[s] for s in self.states], dtype=np.float64)

    # -----------------------------------------------------------------------
    # Utility for BacktestRunner / SignalFilter integration
    # -----------------------------------------------------------------------

    def regime_at(self, bar: OHLCVBar, history: List[OHLCVBar]) -> str:
        """
        Causal regime label for a single bar (no future).
        Suitable for use inside ReplayView loop at time T.
        """
        idx = self._label_bar_causal(bar, history)
        return self.states[idx]

    def is_fitted_for(self, bars: BarSeries) -> bool:
        """Check if fitted bars match the given BarSeries length (simple sanity)."""
        return self._fitted and self._n_bars == len(bars)

