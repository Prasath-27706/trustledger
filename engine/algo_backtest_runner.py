"""
Step 5 — AlgoBacktestRunner: algorithmic backtesting (QuantConnect/LEAN-style).

Per BACKTESTING_ENGINE_BUILD_PLAN.md (Step 5) — READ CAREFULLY:
  - AlgoBacktestRunner.run() MUST instantiate and drive ReplayEngine. There is
    NO second, independent bar-iteration loop. Every bar advances via
    ReplayEngine.step_forward() and every fill via simulate_fill().
  - Strategy.on_data() is deliberately shaped like QuantConnect's OnData(slice)
    — one callback per bar, returns a list of orders.
  - compute_pbo() is the SAME standalone implementation used elsewhere (Layer 2).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional

from state.replay_state import OHLCVBar, ReplayState
from engine.replay_engine import ClosedTrade, ReplayEngine
from engine.fill_simulation import Order
from layer2_validation.pbo import (
    compute_pbo,
)


@dataclass
class BacktestReport:
    symbol: str = ""
    start_time: str = ""
    end_time: str = ""
    total_bars: int = 0
    initial_balance: float = 0.0
    final_balance: float = 0.0
    total_pnl: float = 0.0
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    expectancy: float = 0.0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    calmar_ratio: float = 0.0
    cagr: float = 0.0
    max_drawdown_pct: float = 0.0
    max_drawdown_bars: int = 0
    avg_trade_pnl: float = 0.0
    avg_winner: float = 0.0
    avg_loser: float = 0.0
    avg_hold_bars: float = 0.0
    recovery_bars: int = 0
    pbo_score: Optional[float] = None
    equity_curve: List[float] = field(default_factory=list)
    trades: List[Dict] = field(default_factory=list)
    pipeline_snapshots: List[Dict] = field(default_factory=list)
    monthly_returns: Dict[str, float] = field(default_factory=dict)
    total_commission: float = 0.0
    total_swap: float = 0.0
    # Forex-Tester-style report fields (from engine.get_metrics()).
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    net_profit: float = 0.0
    reward_risk_ratio: float = 0.0
    max_win_streak: int = 0
    max_loss_streak: int = 0
    restoration_factor: float = 0.0
    reliability_factor: float = 0.0
    max_trade_profit: float = 0.0
    max_trade_loss: float = 0.0
    fill_mode: str = "intrabar"
    profit_chart: List[Dict] = field(default_factory=list)


class Strategy(ABC):
    """User-defined strategy logic — same shape as QuantConnect's OnData."""

    name: str = "unnamed"

    @abstractmethod
    def on_data(self, bar: OHLCVBar, portfolio: "Portfolio") -> List[Order]:
        """Called once per revealed bar. Return market orders to submit.

        Orders submitted here fill against the NEXT bar's open (no look-ahead)."""
        raise NotImplementedError

    def on_start(self, bars: List[OHLCVBar]) -> None:
        pass

    def on_stop(self) -> None:
        pass


class Portfolio:
    """Read-only account facade handed to Strategy.on_data()."""

    def __init__(self, engine: ReplayEngine) -> None:
        self._engine = engine

    @property
    def balance(self) -> float:
        return self._engine.balance

    @property
    def equity(self) -> float:
        state = self._engine.get_state()
        return state.get("equity", self.balance)

    @property
    def open_trades(self) -> List[Dict]:
        return [p.as_dict() for p in self._engine.positions]

    @property
    def has_open_trades(self) -> bool:
        return len(self._engine.positions) > 0

    def can_trade(self) -> bool:
        return bool(self._engine.state.gate_approved)


class SMAStrategy(Strategy):
    """Reference MA-crossover strategy (QuantConnect-style, returns orders)."""
    name = "SMA Crossover"

    def __init__(self, fast_period: int = 10, slow_period: int = 30,
                 volume: float = 0.01, tp_pips: float = 50.0, sl_pips: float = 30.0):
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.volume = volume
        self.tp_pips = tp_pips
        self.sl_pips = sl_pips
        self._fast: List[float] = []
        self._slow: List[float] = []
        self._symbol = "EURUSD.m"

    def on_start(self, bars: List[OHLCVBar]) -> None:
        self._fast = []
        self._slow = []
        if bars:
            self._symbol = bars[0].symbol

    def on_data(self, bar: OHLCVBar, portfolio: Portfolio) -> List[Order]:
        self._fast.append(bar.close)
        self._slow.append(bar.close)
        if len(self._fast) > self.fast_period:
            self._fast.pop(0)
        if len(self._slow) > self.slow_period:
            self._slow.pop(0)

        if len(self._fast) < self.fast_period or len(self._slow) < self.slow_period:
            return []

        fast = sum(self._fast) / len(self._fast)
        slow = sum(self._slow) / len(self._slow)
        prev_fast = sum(self._fast[:-1]) / len(self._fast[:-1]) if len(self._fast) > 1 else fast
        prev_slow = sum(self._slow[:-1]) / len(self._slow[:-1]) if len(self._slow) > 1 else slow

        sides = {t["side"] for t in portfolio.open_trades}
        orders: List[Order] = []
        if fast > slow and prev_fast <= prev_slow and "BUY" not in sides:
            orders.append(Order(side="BUY", size=self.volume, symbol=self._symbol))
        elif fast < slow and prev_fast >= prev_slow and "SELL" not in sides:
            orders.append(Order(side="SELL", size=self.volume, symbol=self._symbol))
        return orders


def execute_strategy_code(code: str) -> "Strategy":
    """
    Dynamically execute a user-provided Python strategy code string.

    The code must define exactly one class that inherits the new Strategy ABC
    (on_data(bar, portfolio) -> List[Order]). Returns an instance or raises
    ValueError.
    """
    import textwrap
    namespace = {
        "Strategy": Strategy,
        "Order": Order,
        "OHLCVBar": OHLCVBar,
        "Portfolio": Portfolio,
    }
    try:
        exec(textwrap.dedent(code), namespace)
    except SyntaxError as e:
        raise ValueError(f"Syntax error in strategy code: {e}")

    strategy_classes = [
        v for v in namespace.values()
        if isinstance(v, type) and issubclass(v, Strategy) and v is not Strategy
    ]
    if not strategy_classes:
        raise ValueError(
            "No class inheriting Strategy found in strategy code. "
            "Define one with on_data(bar, portfolio) -> [Order]."
        )
    if len(strategy_classes) > 1:
        raise ValueError(
            f"Multiple Strategy subclasses found: {[c.__name__ for c in strategy_classes]}"
        )

    cls = strategy_classes[0]
    try:
        instance = cls()
    except TypeError as e:
        raise ValueError(f"Could not instantiate strategy {cls.__name__}: {e}")
    return instance


class AlgoBacktestRunner:
    """
    Runs a Strategy over historical bars by driving the shared ReplayEngine.
    """

    def __init__(
        self,
        data: List[OHLCVBar],
        strategy: Strategy,
        initial_balance: float = 10000.0,
        use_pipeline: bool = True,
        fill_mode: str = "intrabar",
        account_config=None,
        timeframe: str = "1m",
    ) -> None:
        self.data = data
        self.strategy = strategy
        self.initial_balance = initial_balance
        self.use_pipeline = use_pipeline
        self._pipeline_enabled = use_pipeline
        self.fill_mode = fill_mode
        self.account_config = account_config
        self.timeframe = timeframe
        self._last_engine: Optional["ReplayEngine"] = None

    def _make_engine(self, state: ReplayState) -> ReplayEngine:
        from layer3_regime.classifier import RegimeClassifier
        from layer4_calibration.engine import IncrementalCalibration
        return ReplayEngine(
            data=self.data,
            state=state,
            regime_classifier=RegimeClassifier(),
            calibration_engine=IncrementalCalibration(),
            timeframe=self.timeframe,
            initial_balance=self.initial_balance,
            pipeline_enabled=self.use_pipeline,
            fill_mode=self.fill_mode,
            account_config=self.account_config,
        )

    def run(self, start: datetime, end: datetime) -> BacktestReport:
        state = ReplayState(
            instrument=self.data[0].symbol if self.data else "?",
            mode="algo_backtest",
        )
        engine = self._make_engine(state)
        self._last_engine = engine
        portfolio = Portfolio(engine)

        self.strategy.on_start(self.data)

        # ---- DRIVE the shared ReplayEngine: the only iteration loop -------
        equity_curve: List[float] = []
        snapshots: List[Dict] = []
        first_idx = max(0, engine._binary_search(start))
        engine.jump_to(start)
        if engine.state.current_bar_index != first_idx:
            engine.state.update(current_bar_index=first_idx,
                                current_bar=self.data[first_idx])

        # Re-step from the start index so the classifier/calibration window and
        # equity curve begin cleanly at `start`.
        while True:
            if not self.use_pipeline:
                # Pipeline disabled: keep a per-bar snapshot with gate open.
                bar = engine.state.current_bar
                if bar is not None:
                    snapshots.append({
                        "bar_index": engine.state.current_bar_index,
                        "timestamp": bar.timestamp, "price": bar.close,
                        "regime": "n/a", "epistemic_u": None, "m_t": None,
                        "gate_approved": True,
                    })

            bar = engine.state.current_bar
            if bar is None:
                engine.step_forward()
                bar = engine.state.current_bar
            if bar is None:
                break

            ts = self._parse(bar.timestamp)
            if ts > end:
                break

            # Strategy emits orders for THIS bar; they fill next bar's open.
            # The pipeline gate intercepts at the fill layer: orders attempted
            # while the gate is closed are blocked and logged as shadows, so
            # the ON run keeps a truthful counterfactual ledger.
            try:
                orders = self.strategy.on_data(bar, portfolio)
                for order in orders:
                    engine.place_order(order)
            except Exception as e:  # a strategy bug must not abort the run
                print(f"[AlgoBacktestRunner] strategy.on_data error: {e}")

            if self.use_pipeline:
                snapshots.append(engine._last_snapshot or {})
            equity_curve.append(engine.get_state().get("equity", self.initial_balance))

            nxt = engine.step_forward()
            if nxt is None:
                break

        # Close any remaining open positions at the last available bar.
        if engine.positions:
            engine.close_all(reason="END", bar=self.data[-1],
                             bar_idx=len(self.data) - 1)

        # Final equity point.
        equity_curve.append(engine.get_state().get("equity", engine.balance))

        trades = [t.as_dict() for t in engine.closed_trades]
        winners = [t for t in engine.closed_trades if t.pnl > 0]
        losers = [t for t in engine.closed_trades if t.pnl <= 0]
        pnls = [t.pnl for t in engine.closed_trades]
        gross_win = sum(p.pnl for p in winners)
        gross_loss = abs(sum(p.pnl for p in losers))
        profit_factor = (gross_win / gross_loss) if gross_loss > 0 else 0.0
        expectancy = (sum(pnls) / len(pnls)) if pnls else 0.0

        # Sortino, Calmar, CAGR, hold bars, monthly returns, drawdown metrics.
        total_bars_n = len(self.data) or 1
        avg_trade = sum(pnls) / len(pnls) if pnls else 0.0
        avg_winner = sum(p.pnl for p in winners) / len(winners) if winners else 0.0
        avg_loser = sum(p.pnl for p in losers) / len(losers) if losers else 0.0
        hold_bars = [
            max(0, (t.exit_bar_idx if t.exit_bar_idx is not None else 0) - t.entry_bar_idx)
            for t in engine.closed_trades
        ]
        avg_hold = sum(hold_bars) / len(hold_bars) if hold_bars else 0.0

        returns = [p / self.initial_balance for p in pnls] if pnls else []
        mean_ret = sum(returns) / len(returns) if returns else 0.0
        var = sum((r - mean_ret) ** 2 for r in returns) / len(returns) if len(returns) > 1 else 0.0
        std = var ** 0.5
        sqrt_annual = (252 * 24 * 60) ** 0.5
        sharpe = min(mean_ret / std * sqrt_annual, 999.99) if std > 0 else 0.0
        downside = [r for r in returns if r < 0]
        downside_std = (sum((r - 0) ** 2 for r in downside) / len(downside)) ** 0.5 if downside else 0.0
        sortino = min(mean_ret / downside_std * sqrt_annual, 999.99) if downside_std > 0 else 0.0

        equity = equity_curve or [self.initial_balance]
        peak = equity[0]
        max_dd = 0.0
        max_dd_idx = 0
        for i, v in enumerate(equity):
            if v > peak:
                peak = v
            dd = (peak - v) / peak if peak > 0 else 0.0
            if dd > max_dd:
                max_dd = dd
                max_dd_idx = i
        max_dd_pct = max_dd * 100.0
        recovery = len(equity)
        if max_dd_idx < len(equity) - 1:
            peak_val = equity[max_dd_idx]
            for i in range(max_dd_idx, len(equity)):
                if equity[i] >= peak_val:
                    recovery = i - max_dd_idx
                    break
        years = max(total_bars_n / (252.0 * 1440.0), 1.0 / 365.0)
        final_bal = equity[-1] if equity else self.initial_balance
        cagr = ((final_bal / self.initial_balance) ** (1.0 / years) - 1.0) * 100 if self.initial_balance > 0 else 0.0
        calmar = min(cagr / (max_dd_pct + 1e-10), 999.99) if max_dd_pct > 0 else 0.0

        monthly: Dict[str, float] = {}
        for t in engine.closed_trades:
            if t.exit_time:
                key = str(t.exit_time)[:7]
                monthly[key] = monthly.get(key, 0.0) + t.pnl

        report = BacktestReport(
            symbol=engine.state.instrument,
            start_time=self.data[0].timestamp if self.data else "",
            end_time=self.data[-1].timestamp if self.data else "",
            total_bars=len(self.data),
            initial_balance=self.initial_balance,
            final_balance=round(engine.balance, 2),
            total_pnl=round(engine.balance - self.initial_balance, 6),
            total_trades=len(trades),
            winning_trades=len(winners),
            losing_trades=len(losers),
            win_rate=round(len(winners) / len(trades), 4) if trades else 0.0,
            profit_factor=round(profit_factor, 4),
            expectancy=round(expectancy, 6),
            sharpe_ratio=round(sharpe, 4),
            sortino_ratio=round(sortino, 4),
            calmar_ratio=round(calmar, 4),
            cagr=round(cagr, 4),
            max_drawdown_pct=round(max_dd_pct, 4),
            max_drawdown_bars=len(equity) - max_dd_idx,
            avg_trade_pnl=round(avg_trade, 6),
            avg_winner=round(avg_winner, 6),
            avg_loser=round(avg_loser, 6),
            avg_hold_bars=round(avg_hold, 2),
            recovery_bars=recovery,
            pbo_score=compute_pbo(engine.closed_trades),
            equity_curve=equity,
            trades=trades,
            pipeline_snapshots=snapshots,
            monthly_returns={k: round(v, 4) for k, v in sorted(monthly.items())},
            total_commission=round(engine.total_commission, 2),
            total_swap=round(engine.total_swap, 2),
            fill_mode=self.fill_mode,
            profit_chart=engine.profit_chart,
            **{
                k: v for k, v in engine.get_metrics().items()
                if k in {
                    "gross_profit", "gross_loss", "net_profit",
                    "reward_risk_ratio", "max_win_streak", "max_loss_streak",
                    "restoration_factor", "reliability_factor",
                    "max_trade_profit", "max_trade_loss",
                }
            },
        )
        self.strategy.on_stop()
        return report

    @staticmethod
    def _parse(ts: str) -> datetime:
        try:
            return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        except ValueError:
            return datetime.fromisoformat(str(ts).replace(" ", "T"))
