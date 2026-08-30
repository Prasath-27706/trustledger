"""
ExperimentRunner: orchestrates the three-arm controlled experiment.

A = TopBottomEA baseline (no filter)
B = TopBottomEA + RF VOL_EXPANSION filter
C = TopBottomEA + EDL-K2 VOL_EXPANSION filter

All three arms share identical data, config, and replay sequence.
Only the filtering layer differs.

Architecture: Phase 10D specification.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from backtest.bar_series import BarSeries
from backtest.replay_core import ReplayCore
from backtest.replay_view import ReplayView
from backtest.strategy import Strategy
from backtest.top_bottom_strategy import TopBottomStrategy
from backtest.execution_simulator import (
    ExecutionConfig, ExecutionSimulator, Order, Fill, ClosedTrade,
)
from backtest.portfolio_risk_engine import (
    RiskConfig, PortfolioRiskEngine, AccountState,
)
from backtest.trustledger_integration import (
    PredictionProvider, Prediction, SignalFilter,
)
from backtest.analytics import AnalyticsEngine, FinancialMetrics, ComparisonTable


# ---------------------------------------------------------------------------
# RF prediction provider (simple threshold-based)
# ---------------------------------------------------------------------------
class RFPredictionProvider(PredictionProvider):
    """RF VOL_EXPANSION prediction using simple ATR-based heuristic.

    For the first controlled experiment, we simulate RF predictions using
    a threshold on ATR ratio (future_range / (sqrt(H) * ATR)).
    This is the same signal the RF model was trained on.
    """

    def __init__(self, threshold: float = 0.75, lookback: int = 20) -> None:
        self._threshold = threshold
        self._lookback = lookback
        self._feature_names = ["atr_ratio"]

    def predict_at(self, timestamp: str, bar: Any,
                   history: List[Any]) -> Optional[Prediction]:
        if len(history) < self._lookback:
            return None

        # Compute ATR ratio as proxy for RF prediction
        closes = [b.close for b in history[-self._lookback:]]
        highs = [b.high for b in history[-self._lookback:]]
        lows = [b.low for b in history[-self._lookback:]]

        # Current ATR approximation
        trs = []
        for i in range(1, len(highs)):
            tr = max(highs[i] - lows[i], abs(highs[i] - closes[i-1]), abs(lows[i] - closes[i-1]))
            trs.append(tr)
        atr = sum(trs) / len(trs) if trs else 0.0001

        # Future range estimate (simplified: use recent volatility)
        recent_range = max(highs[-5:]) - min(lows[-5:]) if len(highs) >= 5 else 0.0
        norm_ratio = recent_range / (atr * (10 ** 0.5)) if atr > 0 else 0.0

        vol_prob = min(1.0, norm_ratio / 2.0)  # normalise to [0, 1]

        return Prediction(
            timestamp=timestamp,
            vol_expansion_prob=vol_prob,
            belief_high_vol=vol_prob,
            belief_trending=0.0,
            belief_ranging=1.0 - vol_prob,
            uncertainty=0.0,
            ood_score=0.0,
            regime="HIGH_VOLATILITY" if vol_prob > self._threshold else "RANGING",
        )

    def get_feature_names(self) -> List[str]:
        return self._feature_names


# ---------------------------------------------------------------------------
# EDL prediction provider (production model wrapper)
# ---------------------------------------------------------------------------
class EDLK2PredictionProvider(PredictionProvider):
    """EDL-K2 VOL_EXPANSION prediction using production model.

    Wraps MultiTfEDL for 1H predictions.
    """

    def __init__(self, model_dir: str = "models/1h") -> None:
        self._model_dir = model_dir
        self._model = None
        self._feature_names = ["atr_close", "adx", "realised_vol", "log_return"]

    def _ensure_loaded(self) -> bool:
        if self._model is not None:
            return True
        try:
            import sys
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from layer3_regime.multi_tf_edl import MultiTfEDL
            self._model = MultiTfEDL()
            return True
        except ImportError:
            return False

    def predict_at(self, timestamp: str, bar: Any,
                   history: List[Any]) -> Optional[Prediction]:
        if not self._ensure_loaded():
            return None
        if len(history) < 30:
            return None

        try:
            import numpy as np
            from layer3_regime.multi_tf_features import extract_features

            closes = np.array([b.close for b in history], dtype=np.float64)
            highs = np.array([b.high for b in history], dtype=np.float64)
            lows = np.array([b.low for b in history], dtype=np.float64)

            X, meta = extract_features(closes, highs, lows)
            if X is None or len(X) == 0:
                return None

            features = X[-1]
            result = self._model.predict(features, "1H")
            if result is None:
                return None

            beliefs = result.get("beliefs", {})
            vol_prob = beliefs.get("HIGH_VOLATILITY", 0.0)

            return Prediction(
                timestamp=timestamp,
                vol_expansion_prob=vol_prob,
                belief_high_vol=vol_prob,
                belief_trending=beliefs.get("TRENDING", 0.0),
                belief_ranging=beliefs.get("RANGING", 0.0),
                uncertainty=result.get("epistemic_uncertainty_u", 0.0),
                ood_score=result.get("ood_score", 0.0),
                regime=result.get("predicted_regime", "UNKNOWN"),
            )
        except Exception:
            return None

    def get_feature_names(self) -> List[str]:
        return self._feature_names


# ---------------------------------------------------------------------------
# Experiment arm configuration
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ArmConfig:
    """Configuration for a single experiment arm."""
    name: str
    description: str
    filter_threshold: Optional[float] = None  # None = no filter (baseline)
    filter_mode: str = "max"  # "max" = reject if vol > threshold
    prediction_provider: Optional[PredictionProvider] = None


# ---------------------------------------------------------------------------
# Experiment results
# ---------------------------------------------------------------------------
@dataclass
class ArmResult:
    """Results from a single experiment arm."""
    config: ArmConfig
    financial: FinancialMetrics
    trades: List[ClosedTrade]
    equity_curve: List[float]
    signal_log: List[Dict]
    rejected_signals: List[Dict]
    elapsed_seconds: float


@dataclass
class ExperimentResults:
    """Complete three-arm experiment results."""
    arm_a: ArmResult
    arm_b: ArmResult
    arm_c: ArmResult
    comparison: ComparisonTable
    disagreement: Any  # DisagreementAnalysis
    # Raw data for report
    bars: BarSeries
    rf_signals: List[Dict]
    edl_signals: List[Dict]


# ---------------------------------------------------------------------------
# ExperimentRunner
# ---------------------------------------------------------------------------
class ExperimentRunner:
    """Orchestrate the three-arm controlled experiment.

    Key constraint: A, B, C must use identical data, config, EA, and replay.
    Only the filtering layer differs.
    """

    def __init__(
        self,
        bars: BarSeries,
        config: Dict[str, Any],
        rf_threshold: float = 0.75,
        edl_threshold: float = 0.75,
    ) -> None:
        self._bars = bars
        self._config = config
        self._rf_threshold = rf_threshold
        self._edl_threshold = edl_threshold

        # Shared components
        self._exec_config = ExecutionConfig(
            spread_points=config.get("spread_points", 0),
            commission_per_lot=config.get("commission_per_lot", 0),
            swap_long_points=config.get("swap_long", 0),
            swap_short_points=config.get("swap_short", 0),
        )
        self._risk_config = RiskConfig(
            initial_balance=config.get("initial_balance", 10000.0),
        )

    def run(self, verbose: bool = False) -> ExperimentResults:
        """Execute all three arms with identical conditions."""
        start = time.time()

        # Create arms
        arm_a = ArmConfig(name="A_BASELINE", description="TopBottomEA baseline (no filter)")
        arm_b = ArmConfig(
            name="B_RF",
            description="TopBottomEA + RF VOL_EXPANSION filter",
            filter_threshold=self._rf_threshold,
            prediction_provider=RFPredictionProvider(threshold=self._rf_threshold),
        )
        arm_c = ArmConfig(
            name="C_EDL",
            description="TopBottomEA + EDL-K2 VOL_EXPANSION filter",
            filter_threshold=self._edl_threshold,
            prediction_provider=EDLK2PredictionProvider(),
        )

        # Run each arm
        if verbose:
            print(f"Running arm A (baseline)...")
        result_a = self._run_arm(arm_a)

        if verbose:
            print(f"Running arm B (RF filter)...")
        result_b = self._run_arm(arm_b)

        if verbose:
            print(f"Running arm C (EDL filter)...")
        result_c = self._run_arm(arm_c)

        # Compute comparison
        analytics = AnalyticsEngine()
        comparison = analytics.compute_comparison(
            result_a.financial, result_b.financial, result_c.financial,
            b_retention=self._retention(result_a, result_b),
            c_retention=self._retention(result_a, result_c),
            b_rejected_win_rate=self._rejected_win_rate(result_b),
            c_rejected_win_rate=self._rejected_win_rate(result_c),
        )

        # Disagreement analysis
        disagreement = analytics.compute_disagreement(
            result_b.signal_log, result_c.signal_log
        )

        elapsed = time.time() - start
        if verbose:
            print(f"Experiment completed in {elapsed:.1f}s")

        return ExperimentResults(
            arm_a=result_a,
            arm_b=result_b,
            arm_c=result_c,
            comparison=comparison,
            disagreement=disagreement,
            bars=self._bars,
            rf_signals=result_b.signal_log,
            edl_signals=result_c.signal_log,
        )

    def _run_arm(self, arm: ArmConfig) -> ArmResult:
        """Run a single experiment arm."""
        start = time.time()

        # Create fresh instances (identical starting state)
        strategy = TopBottomStrategy()
        exec_sim = ExecutionSimulator(self._exec_config)
        portfolio = PortfolioRiskEngine(self._risk_config, self._exec_config)

        # Signal filter
        signal_filter = None
        if arm.prediction_provider is not None:
            signal_filter = SignalFilter(
                provider=arm.prediction_provider,
                max_vol_expansion=arm.filter_threshold or 1.0,
            )

        # Replay
        core = ReplayCore(self._bars)
        view = ReplayView(core)
        equity_curve: List[float] = []
        signal_log: List[Dict] = []
        rejected_signals: List[Dict] = []

        strategy.on_start(view, self._bars)

        for i in range(len(self._bars)):
            bar = core.step_forward()
            if bar is None:
                break

            view = ReplayView(core)
            account = portfolio.get_account_state(price=bar.close)

            # Check SL/TP on existing positions
            for pos in list(portfolio.positions):
                result = exec_sim.resolve_sl_tp(pos, bar)
                if result is not None:
                    reason, price = result
                    portfolio.close_position(pos.ticket, price, bar.timestamp, reason)

            # Strategy generates orders
            try:
                orders = strategy.on_data(view, account)
            except Exception:
                orders = []

            # Process orders
            for order in orders:
                if signal_filter is not None:
                    accepted = signal_filter.should_trade(view)
                    pred = signal_filter.get_prediction(view)
                    prob = pred.vol_expansion_prob if pred else None

                    sig_entry = {
                        "timestamp": bar.timestamp,
                        "side": order.side,
                        "accepted": accepted,
                        "probability": prob,
                    }

                    if not accepted:
                        rejected_signals.append(sig_entry)
                        signal_log.append(sig_entry)
                        continue
                    else:
                        signal_log.append(sig_entry)

                # Fill at next bar open
                next_bar = core.peek_next()
                if next_bar is None:
                    continue

                fill = exec_sim.fill_market(order, bar, next_bar)
                position = portfolio.apply_fill(fill)

            # Record equity
            eq = portfolio.get_account_state(price=bar.close)
            equity_curve.append(eq.equity)

        # Close remaining positions
        last_bar = self._bars[-1]
        for pos in list(portfolio.positions):
            portfolio.close_position(pos.ticket, last_bar.close, last_bar.timestamp, "END")

        final = portfolio.get_account_state(price=last_bar.close)
        equity_curve.append(final.equity)

        # Compute financial metrics
        analytics = AnalyticsEngine()
        financial = analytics.compute_financial(
            portfolio.closed_trades, equity_curve,
            self._risk_config.initial_balance, final.equity,
        )

        return ArmResult(
            config=arm,
            financial=financial,
            trades=portfolio.closed_trades,
            equity_curve=equity_curve,
            signal_log=signal_log,
            rejected_signals=rejected_signals,
            elapsed_seconds=time.time() - start,
        )

    def _retention(self, baseline: ArmResult, filtered: ArmResult) -> float:
        """Percentage of baseline trades retained by filter."""
        if baseline.financial.total_trades == 0:
            return 100.0
        return (filtered.financial.total_trades / baseline.financial.total_trades * 100)

    def _rejected_win_rate(self, result: ArmResult) -> float:
        """Win rate of trades that were rejected by the filter."""
        rejected = [s for s in result.rejected_signals if "pnl" in s]
        if not rejected:
            return 0.0
        winners = [s for s in rejected if s["pnl"] > 0]
        return len(winners) / len(rejected)
