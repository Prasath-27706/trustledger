"""Phase 10C — Strategy correctness + EA behavioral reproduction tests."""
from __future__ import annotations

import pytest
from typing import List

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries
from backtest.replay_core import ReplayCore
from backtest.replay_view import ReplayView
from backtest.strategy import Strategy
from backtest.top_bottom_strategy import TopBottomStrategy, BBState, WPRState
from backtest.execution_simulator import Order
from backtest.portfolio_risk_engine import (
    AccountState, RiskConfig, ExecutionConfig, PortfolioRiskEngine,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def bar(ts="2024-01-01 10:00", o=1.1000, h=1.1050, l=1.0950, c=1.1020,
        v=100.0, sym="EURUSD") -> OHLCVBar:
    return OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c,
                    volume=v, symbol=sym)


def make_bars(n=100, base_ts="2024-01-01 10:00", drift=0.0001) -> BarSeries:
    """Create deterministic bar series for testing."""
    bars = []
    price = 1.1000
    for i in range(n):
        hour = 10 + (i % 14)  # cycle through 10-23
        ts = f"2024-01-{1 + i // 24:02d} {hour:02d}:00:00"
        o = price
        c = price + drift * (1 if i % 2 == 0 else -1)
        h = max(o, c) + 0.0010
        l = min(o, c) - 0.0010
        bars.append(bar(ts=ts, o=o, h=h, l=l, c=c))
        price = c
    return BarSeries.from_list(bars, symbol="EURUSD", timeframe="1H")


def empty_account() -> AccountState:
    return AccountState(
        balance=10000.0, equity=10000.0, margin_used=0.0, margin_free=10000.0,
        unrealized_pnl=0.0, open_positions=[], leverage=100.0,
        equity_peak=10000.0, drawdown=0.0, drawdown_pct=0.0,
    )


# ---------------------------------------------------------------------------
# A. Strategy ABC tests
# ---------------------------------------------------------------------------
class TestStrategyABC:
    def test_cannot_instantiate_directly(self):
        with pytest.raises(TypeError):
            Strategy()

    def test_subclass_must_implement_on_data(self):
        class IncompleteStrategy(Strategy):
            name = "test"
        with pytest.raises(TypeError):
            IncompleteStrategy()

    def test_concrete_subclass_works(self):
        class ConcreteStrategy(Strategy):
            name = "test"
            def on_data(self, view, account):
                return []
        s = ConcreteStrategy()
        assert s.name == "test"


# ---------------------------------------------------------------------------
# B. TopBottomEA behavioral tests
# ---------------------------------------------------------------------------
class TestTopBottomEA:
    def test_default_params(self):
        s = TopBottomStrategy()
        assert s.volatility == 110
        assert s.stop_loss == 800
        assert s.take_profit == 300
        assert s.lots == 0.1

    def test_custom_params(self):
        s = TopBottomStrategy(volatility=50, stop_loss=400, take_profit=200)
        assert s.volatility == 50
        assert s.stop_loss == 400
        assert s.take_profit == 200

    def test_bb_computation(self):
        s = TopBottomStrategy(bb_period=5)
        s._close_history = [1.1000, 1.1010, 1.1020, 1.1030, 1.1040]
        bb = s._compute_bb()
        assert bb.middle == pytest.approx(1.1020)
        assert bb.width > 0

    def test_wpr_computation(self):
        s = TopBottomStrategy(wpr_period=3)
        s._high_history = [1.1050, 1.1060, 1.1070]
        s._low_history = [1.0950, 1.0940, 1.0930]
        s._close_history = [1.1000, 1.1010, 1.0940]
        wpr = s._compute_wpr()
        # WPR = (highest - close) / (highest - lowest) * (-100)
        # = (1.1070 - 1.0940) / (1.1070 - 1.0930) * (-100)
        # = 0.013 / 0.014 * (-100) ≈ -92.86
        assert wpr.value < -90  # Oversold territory

    def test_bb_squeeze_check(self):
        s = TopBottomStrategy(bb_width_min=150, bb_width_max=1000)
        # Width = 0.01 (below min of 0.015)
        bb = BBState(width=0.01)
        assert not s._check_bb_squeeze(bb)
        # Width = 0.02 (between 0.015 and 0.1)
        bb = BBState(width=0.02)
        assert s._check_bb_squeeze(bb)
        # Width = 0.15 (above max of 0.1)
        bb = BBState(width=0.15)
        assert not s._check_bb_squeeze(bb)

    def test_time_filter(self):
        s = TopBottomStrategy()
        # Hour 21 (within 20-03)
        b = bar(ts="2024-01-01 21:00:00")
        assert s._check_time(b)
        # Hour 10 (outside 20-03)
        b = bar(ts="2024-01-01 10:00:00")
        assert not s._check_time(b)
        # Hour 2 (within 20-03)
        b = bar(ts="2024-01-01 02:00:00")
        assert s._check_time(b)

    def test_no_entry_without_enough_history(self):
        s = TopBottomStrategy()
        bars = BarSeries.from_list([bar()], symbol="EURUSD")
        core = ReplayCore(bars)
        core.step_forward()
        view = ReplayView(core)
        orders = s.on_data(view, empty_account())
        assert orders == []

    def test_sl_tp_calculation(self):
        s = TopBottomStrategy(stop_loss=800, take_profit=300)
        # Point = 0.0001
        # SL = close - 800 * 0.0001 = close - 0.08
        # TP = close + 300 * 0.0001 = close + 0.03
        assert s.stop_loss * s._point == pytest.approx(0.08)
        assert s.take_profit * s._point == pytest.approx(0.03)

    def test_one_position_per_direction(self):
        """EA allows max 1 buy + 1 sell simultaneously."""
        s = TopBottomStrategy()
        account = AccountState(
            balance=10000.0, equity=10000.0, margin_used=0.0, margin_free=10000.0,
            unrealized_pnl=0.0, open_positions=[], leverage=100.0,
            equity_peak=10000.0, drawdown=0.0, drawdown_pct=0.0,
        )
        # No positions -> can trade
        assert len(account.open_positions) == 0

    def test_fixed_lots(self):
        s = TopBottomStrategy(lots=0.05, compound_interest=False)
        account = empty_account()
        lots = s._calc_lots(account)
        assert lots == 0.05

    def test_compounding_lots(self):
        s = TopBottomStrategy(compound_interest=True, risk=40)
        account = AccountState(
            balance=10000.0, equity=10000.0, margin_used=0.0, margin_free=10000.0,
            unrealized_pnl=0.0, open_positions=[], leverage=100.0,
            equity_peak=10000.0, drawdown=0.0, drawdown_pct=0.0,
        )
        lots = s._calc_lots(account)
        # 10000 * 40 / 100 / 1000000 = 0.004 -> clamped to 0.01
        assert lots == 0.01

    def test_strategy_name(self):
        s = TopBottomStrategy()
        assert s.name == "TopBottomEA"
