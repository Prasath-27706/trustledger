"""
BacktestRunner: orchestrates the complete backtesting pipeline.

Drives: DataEngine → ReplayCore → Strategy → ExecutionSimulator → PortfolioRiskEngine

Architecture: Section 13 of PHASE10_BACKTEST_ENGINE_ARCHITECTURE.md (Rev 2).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries
from backtest.data_engine import DataEngine
from backtest.replay_core import ReplayCore
from backtest.replay_view import ReplayView
from backtest.strategy import Strategy
from backtest.execution_simulator import (
    ExecutionConfig, ExecutionSimulator, Order, Fill, Position, ClosedTrade,
)
from backtest.portfolio_risk_engine import (
    RiskConfig, PortfolioRiskEngine, AccountState, ClosedTrade as PRClosedTrade,
)
from backtest.trustledger_integration import PredictionProvider, SignalFilter, Prediction


# ---------------------------------------------------------------------------
# BacktestConfig
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class BacktestConfig:
    """Complete, reproducible backtest configuration."""
    # Data
    symbol: str
    timeframe: str
    date_range: Tuple[str, str]  # (start, end) ISO format

    # Strategy
    strategy_name: str
    strategy_params: Dict[str, Any] = field(default_factory=dict)

    # Execution
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)

    # Risk
    risk: RiskConfig = field(default_factory=RiskConfig)

    # TrustLedger (optional)
    prediction_provider: Optional[str] = None
    prediction_params: Optional[Dict] = None
    signal_filter: Optional[Dict] = None

    # Replay
    fill_mode: str = "BAR_CLOSE"

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, default=str)

    @classmethod
    def from_json(cls, json_str: str) -> "BacktestConfig":
        data = json.loads(json_str)
        return cls(**data)


# ---------------------------------------------------------------------------
# ExperimentManifest
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ExperimentManifest:
    """Immutable metadata that makes a backtest reproducible."""
    experiment_id: str
    created_at: str
    config_hash: str
    data_hash: str
    model_version: str
    random_seed: Optional[int]
    decision_timing: str
    python_version: str
    symbol: str
    timeframe: str
    date_range: Tuple[str, str]
    strategy_name: str
    strategy_params_hash: str

    def verify_reproducibility(self, other: "ExperimentManifest") -> bool:
        """Check if two experiments are reproducible."""
        return (
            self.data_hash == other.data_hash
            and self.model_version == other.model_version
            and self.config_hash == other.config_hash
            and self.random_seed == other.random_seed
        )


# ---------------------------------------------------------------------------
# BacktestResults
# ---------------------------------------------------------------------------
@dataclass
class BacktestResults:
    """Complete results from a backtest run."""
    manifest: ExperimentManifest
    config: BacktestConfig

    # Financial metrics
    total_return_pct: float = 0.0
    net_pnl: float = 0.0
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    expectancy: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0

    # Risk metrics
    max_drawdown: float = 0.0
    max_drawdown_pct: float = 0.0
    equity_volatility: float = 0.0

    # Trade data
    trades: List[ClosedTrade] = field(default_factory=list)
    equity_curve: List[float] = field(default_factory=list)
    balance_curve: List[float] = field(default_factory=list)

    # Signal data (for EDL experiments)
    signal_log: List[Dict] = field(default_factory=list)
    rejected_signals: List[Dict] = field(default_factory=list)

    # Timing
    start_time: str = ""
    end_time: str = ""
    total_bars: int = 0
    elapsed_seconds: float = 0.0


# ---------------------------------------------------------------------------
# ManifestGenerator
# ---------------------------------------------------------------------------
class ManifestGenerator:
    """Generate experiment manifest from config + environment."""

    @staticmethod
    def generate(config: BacktestConfig, experiment_id: str = "EXP-001",
                 data_hash: str = "", model_version: str = "",
                 random_seed: Optional[int] = None) -> ExperimentManifest:
        config_json = config.to_json()
        config_hash = hashlib.sha256(config_json.encode()).hexdigest()[:16]

        strategy_params_hash = hashlib.sha256(
            json.dumps(config.strategy_params, sort_keys=True, default=str).encode()
        ).hexdigest()[:16]

        return ExperimentManifest(
            experiment_id=experiment_id,
            created_at=datetime.now().isoformat(),
            config_hash=config_hash,
            data_hash=data_hash or "unknown",
            model_version=model_version or "none",
            random_seed=random_seed,
            decision_timing=config.fill_mode,
            python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            symbol=config.symbol,
            timeframe=config.timeframe,
            date_range=config.date_range,
            strategy_name=config.strategy_name,
            strategy_params_hash=strategy_params_hash,
        )


# ---------------------------------------------------------------------------
# BacktestRunner
# ---------------------------------------------------------------------------
class BacktestRunner:
    """Orchestrate a complete backtest run.

    Drives the single replay loop through:
    DataEngine → ReplayCore → Strategy → ExecutionSimulator → PortfolioRiskEngine
    """

    def __init__(
        self,
        config: BacktestConfig,
        strategy: Strategy,
        data: Optional[BarSeries] = None,
        data_engine: Optional[DataEngine] = None,
        prediction_provider: Optional[PredictionProvider] = None,
    ) -> None:
        self._config = config
        self._strategy = strategy
        self._data = data
        self._data_engine = data_engine or DataEngine()
        self._prediction_provider = prediction_provider

        # State
        self._exec_sim = ExecutionSimulator(config.execution)
        self._portfolio = PortfolioRiskEngine(config.risk, config.execution)
        self._signal_filter: Optional[SignalFilter] = None
        self._results_rejected: List[Dict] = []

        if prediction_provider is not None:
            filter_params = config.signal_filter or {}
            self._signal_filter = SignalFilter(
                provider=prediction_provider,
                min_vol_expansion=filter_params.get("min_vol_expansion", 0.0),
                max_vol_expansion=filter_params.get("max_vol_expansion", 1.0),
                max_uncertainty=filter_params.get("max_uncertainty", 1.0),
            )

    def run(self, experiment_id: str = "EXP-001",
            data_hash: str = "", model_version: str = "") -> BacktestResults:
        """Execute the backtest.

        Returns BacktestResults with all metrics and trade data.
        """
        start_time = time.time()

        # Load data if not provided
        if self._data is None:
            raise ValueError("No data provided. Pass BarSeries or load via DataEngine.")

        bars = self._data
        n_bars = len(bars)

        # Generate manifest
        manifest = ManifestGenerator.generate(
            self._config, experiment_id, data_hash, model_version
        )

        # Initialize replay
        core = ReplayCore(bars)
        view = ReplayView(core)
        equity_curve: List[float] = []
        balance_curve: List[float] = []

        # Strategy initialization
        self._strategy.on_start(view, bars)

        # Main replay loop
        for i in range(n_bars):
            # Step forward
            bar = core.step_forward()
            if bar is None:
                break

            # Create view for this bar
            view = ReplayView(core)

            # Get account state with current price for accurate equity
            account = self._portfolio.get_account_state(price=bar.close)

            # Check SL/TP on existing positions
            self._check_exits(bar, core)

            # Strategy generates orders
            try:
                orders = self._strategy.on_data(view, account)
            except Exception as e:
                orders = []

            # Process orders
            for order in orders:
                # Apply signal filter if present
                if self._signal_filter is not None:
                    if not self._signal_filter.should_trade(view):
                        self._rejected_signals_log(order, bar)
                        continue

                # Fill market order at next bar's open
                next_bar = core.peek_next()
                if next_bar is None:
                    continue  # No next bar, can't fill

                fill = self._exec_sim.fill_market(order, bar, next_bar)

                # Apply fill to portfolio
                position = self._portfolio.apply_fill(fill)

            # Record equity
            equity = self._portfolio.get_account_state(price=bar.close)
            equity_curve.append(equity.equity)
            balance_curve.append(equity.balance)

        # Close remaining positions at last bar
        last_bar = bars[-1]
        for pos in list(self._portfolio.positions):
            self._portfolio.close_position(
                pos.ticket, last_bar.close, last_bar.timestamp, "END"
            )

        # Final equity
        final_account = self._portfolio.get_account_state(price=last_bar.close)
        equity_curve.append(final_account.equity)
        balance_curve.append(final_account.balance)

        # Compute analytics
        results = self._compute_analytics(
            manifest, equity_curve, balance_curve, time.time() - start_time
        )

        return results

    def _check_exits(self, bar: OHLCVBar, core: ReplayCore) -> None:
        """Check SL/TP on existing positions and close if triggered."""
        for pos in list(self._portfolio.positions):
            result = self._exec_sim.resolve_sl_tp(pos, bar)
            if result is not None:
                reason, price = result
                self._portfolio.close_position(
                    pos.ticket, price, bar.timestamp, reason
                )

    def _rejected_signals_log(self, order: Order, bar: OHLCVBar) -> None:
        """Log rejected signal for analytics."""
        self._results_rejected.append({
            "timestamp": bar.timestamp,
            "side": order.side,
            "size": order.size,
            "reason": "EDL_FILTER",
        })

    def _compute_analytics(
        self,
        manifest: ExperimentManifest,
        equity_curve: List[float],
        balance_curve: List[float],
        elapsed: float,
    ) -> BacktestResults:
        """Compute all analytics from backtest results."""
        trades = self._portfolio.closed_trades
        pnls = [t.pnl for t in trades]
        winners = [t for t in trades if t.pnl > 0]
        losers = [t for t in trades if t.pnl <= 0]

        # Financial metrics
        gross_profit = sum(t.pnl for t in winners)
        gross_loss = abs(sum(t.pnl for t in losers))
        net_pnl = sum(pnls)
        win_rate = len(winners) / len(trades) if trades else 0.0
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0.0
        expectancy = sum(pnls) / len(pnls) if pnls else 0.0
        avg_win = sum(t.pnl for t in winners) / len(winners) if winners else 0.0
        avg_loss = sum(t.pnl for t in losers) / len(losers) if losers else 0.0

        # Drawdown
        peak = equity_curve[0] if equity_curve else 0.0
        max_dd = 0.0
        max_dd_pct = 0.0
        for eq in equity_curve:
            peak = max(peak, eq)
            dd = peak - eq
            dd_pct = dd / peak * 100.0 if peak > 0 else 0.0
            max_dd = max(max_dd, dd)
            max_dd_pct = max(max_dd_pct, dd_pct)

        # Return
        initial = equity_curve[0] if equity_curve else 0.0
        final = equity_curve[-1] if equity_curve else initial
        total_return_pct = ((final - initial) / initial * 100.0) if initial > 0 else 0.0

        # Signal log
        signal_log = self._signal_filter.prediction_log if self._signal_filter else []

        return BacktestResults(
            manifest=manifest,
            config=self._config,
            total_return_pct=total_return_pct,
            net_pnl=net_pnl,
            gross_profit=gross_profit,
            gross_loss=gross_loss,
            total_trades=len(trades),
            winning_trades=len(winners),
            losing_trades=len(losers),
            win_rate=win_rate,
            profit_factor=profit_factor,
            expectancy=expectancy,
            avg_win=avg_win,
            avg_loss=avg_loss,
            max_drawdown=max_dd,
            max_drawdown_pct=max_dd_pct,
            trades=trades,
            equity_curve=equity_curve,
            balance_curve=balance_curve,
            signal_log=signal_log,
            rejected_signals=getattr(self, '_results_rejected', []),
            total_bars=len(self._data) if self._data else 0,
            elapsed_seconds=elapsed,
        )
