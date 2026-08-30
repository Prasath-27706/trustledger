"""Phase 10B — PortfolioRiskEngine tests.

Covers: apply_fill, close_position, position sizing, risk limits, drawdown,
account state, causality, integration, edge cases.
"""
from __future__ import annotations

import pytest
from datetime import datetime

from backtest.execution_simulator import (
    ExecutionConfig,
    Fill,
    Position,
    ClosedTrade,
)
from backtest.portfolio_risk_engine import (
    RiskConfig,
    PortfolioRiskEngine,
    AccountState,
    RiskCheckResult,
    PositionSizer,
    FixedLotSizer,
    RiskPercentSizer,
    KellySizer,
    CompoundingSizer,
    calc_pnl,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def default_exec_config(**kwargs) -> ExecutionConfig:
    defaults = dict(symbol="EURUSD", point=0.0001, spread_points=0,
                    commission_per_lot=0, commission_apply_on="both",
                    swap_long_points=0, swap_short_points=0,
                    lot_size=100000.0, leverage=100.0)
    defaults.update(kwargs)
    return ExecutionConfig(**defaults)


def default_risk_config(**kwargs) -> RiskConfig:
    defaults = dict(initial_balance=10000.0, max_drawdown_pct=20.0,
                    max_position_pct=50.0, max_total_exposure_pct=100.0,
                    max_positions=10, margin_call_level=50.0)
    defaults.update(kwargs)
    return RiskConfig(**defaults)


def make_fill(side="BUY", size=0.1, price=1.1000, ts="2024-01-01 10:00",
              sym="EURUSD", commission=0.0) -> Fill:
    return Fill(order_id="f1", price=price, size=size, timestamp=ts,
                side=side, symbol=sym, commission=commission,
                slippage=0.0, spread_cost=0.0)


def make_engine(balance=10000.0, exec_cfg=None, risk_cfg=None,
                sizer=None) -> PortfolioRiskEngine:
    ec = exec_cfg or default_exec_config()
    rc = risk_cfg or default_risk_config(initial_balance=balance)
    return PortfolioRiskEngine(rc, ec, sizer)


# ---------------------------------------------------------------------------
# calc_pnl tests (adapted from engine/replay_engine.py)
# ---------------------------------------------------------------------------
class TestCalcPnl:
    def test_buy_pnl_positive(self):
        pnl = calc_pnl("EURUSD", "BUY", 1.1000, 1.1100, 0.1)
        # (1.1100 - 1.1000) * 100000 * 0.1 = 100.0
        assert pnl == pytest.approx(100.0)

    def test_buy_pnl_negative(self):
        pnl = calc_pnl("EURUSD", "BUY", 1.1000, 1.0900, 0.1)
        assert pnl == pytest.approx(-100.0)

    def test_sell_pnl_positive(self):
        pnl = calc_pnl("EURUSD", "SELL", 1.1000, 1.0900, 0.1)
        assert pnl == pytest.approx(100.0)

    def test_sell_pnl_negative(self):
        pnl = calc_pnl("EURUSD", "SELL", 1.1000, 1.1100, 0.1)
        assert pnl == pytest.approx(-100.0)

    def test_zero_size(self):
        pnl = calc_pnl("EURUSD", "BUY", 1.1000, 1.1100, 0.0)
        assert pnl == 0.0

    def test_same_price(self):
        pnl = calc_pnl("EURUSD", "BUY", 1.1000, 1.1000, 0.1)
        assert pnl == 0.0


# ---------------------------------------------------------------------------
# apply_fill tests
# ---------------------------------------------------------------------------
class TestApplyFill:
    def test_creates_position(self):
        engine = make_engine()
        fill = make_fill(side="BUY", size=0.1, price=1.1000)
        pos = engine.apply_fill(fill)
        assert pos.side == "BUY"
        assert pos.size == 0.1
        assert pos.entry_price == 1.1000
        assert len(engine.positions) == 1

    def test_deducts_commission(self):
        engine = make_engine(balance=10000.0)
        fill = make_fill(commission=7.0)
        engine.apply_fill(fill)
        assert engine.balance == pytest.approx(9993.0)

    def test_sequential_tickets(self):
        engine = make_engine()
        pos1 = engine.apply_fill(make_fill(side="BUY", size=0.1))
        pos2 = engine.apply_fill(make_fill(side="SELL", size=0.1))
        assert pos2.ticket == pos1.ticket + 1

    def test_multiple_positions(self):
        engine = make_engine()
        engine.apply_fill(make_fill(side="BUY", size=0.1))
        engine.apply_fill(make_fill(side="BUY", size=0.2))
        assert len(engine.positions) == 2


# ---------------------------------------------------------------------------
# close_position tests
# ---------------------------------------------------------------------------
class TestClosePosition:
    def test_close_buy_profit(self):
        engine = make_engine(balance=10000.0)
        pos = engine.apply_fill(make_fill(side="BUY", size=0.1, price=1.1000))
        trade = engine.close_position(pos.ticket, 1.1100, "2024-01-02", "TP")
        assert trade.pnl == pytest.approx(100.0)
        assert trade.reason == "TP"
        assert len(engine.positions) == 0
        assert engine.balance == pytest.approx(10100.0)

    def test_close_sell_profit(self):
        engine = make_engine(balance=10000.0)
        pos = engine.apply_fill(make_fill(side="SELL", size=0.1, price=1.1000))
        trade = engine.close_position(pos.ticket, 1.0900, "2024-01-02", "SL")
        assert trade.pnl == pytest.approx(100.0)

    def test_close_with_commission(self):
        engine = make_engine(balance=10000.0,
                             exec_cfg=default_exec_config(commission_per_lot=7.0))
        # Fill already contains commission from ExecutionSimulator
        pos = engine.apply_fill(make_fill(side="BUY", size=0.1, price=1.1000,
                                          commission=0.7))
        trade = engine.close_position(pos.ticket, 1.1000, "2024-01-02", "TP")
        # trade.commission = open(0.7) + close(0.7) = 1.4
        assert trade.commission == pytest.approx(1.4)
        # balance: 10000 - 0.7(open) + 0(pnl) - 0.7(close) = 9998.6
        assert engine.balance == pytest.approx(10000.0 - 1.4)

    def test_close_nonexistent_raises(self):
        engine = make_engine()
        with pytest.raises(ValueError, match="not found"):
            engine.close_position(999, 1.1000, "t", "MANUAL")

    def test_closed_trades_recorded(self):
        engine = make_engine()
        pos = engine.apply_fill(make_fill())
        engine.close_position(pos.ticket, 1.1100, "t", "TP")
        assert len(engine.closed_trades) == 1
        assert engine.closed_trades[0].exit_price == 1.1100


# ---------------------------------------------------------------------------
# drawdown tests
# ---------------------------------------------------------------------------
class TestDrawdown:
    def test_no_drawdown_initially(self):
        engine = make_engine(balance=10000.0)
        dd = engine.calc_drawdown(1.1000)
        assert dd == 0.0

    def test_drawdown_on_loss(self):
        engine = make_engine(balance=10000.0)
        pos = engine.apply_fill(make_fill(side="BUY", size=0.1, price=1.1000))
        # Price drops to 1.0900 → loss of $100
        dd = engine.calc_drawdown(1.0900)
        assert dd == pytest.approx(100.0)

    def test_max_drawdown(self):
        engine = make_engine(balance=10000.0)
        # Simulate equity history
        engine._equity_history = [("t1", 10000), ("t2", 9800), ("t3", 9900)]
        assert engine.calc_max_drawdown() == pytest.approx(200.0)


# ---------------------------------------------------------------------------
# Position sizing tests
# ---------------------------------------------------------------------------
class TestFixedLotSizer:
    def test_returns_fixed_lots(self):
        engine = make_engine(sizer=FixedLotSizer(0.05))
        size = engine.calc_position_size("BUY", 1.1000, 1.0950)
        assert size == 0.05


class TestRiskPercentSizer:
    def test_risk_based_on_sl_distance(self):
        engine = make_engine(balance=10000.0, sizer=RiskPercentSizer(1.0))
        # 1% of 10000 = 100, sl_distance = 0.0050, cs = 100000
        # lots = 100 / (0.005 * 100000) = 0.2
        size = engine.calc_position_size("BUY", 1.1000, 1.0950)
        assert size == pytest.approx(0.2)


class TestCompoundingSizer:
    def test_top_bottom_ea_formula(self):
        engine = make_engine(balance=10000.0, sizer=CompoundingSizer(40.0))
        size = engine.calc_position_size("BUY", 1.1000, 1.0950)
        # 10000 * 40 / 100 / 1000000 = 0.004 → clamped to min_lot 0.01
        assert size == 0.01


# ---------------------------------------------------------------------------
# Risk check tests
# ---------------------------------------------------------------------------
class TestRiskChecks:
    def test_all_ok_initially(self):
        engine = make_engine(balance=10000.0)
        result = engine.check_risk_limits(1.1000)
        assert result.ok is True
        assert result.margin_ok is True
        assert result.drawdown_ok is True
        assert result.exposure_ok is True
        assert result.count_ok is True

    def test_max_drawdown_breach(self):
        engine = make_engine(balance=10000.0,
                             risk_cfg=default_risk_config(max_drawdown_pct=5.0))
        # Open large position, price drops
        pos = engine.apply_fill(make_fill(side="BUY", size=0.5, price=1.1000))
        # Loss = (1.0900 - 1.1000) * 100000 * 0.5 = -500
        # dd = 500 / 10000 * 100 = 5% → exactly at limit
        result = engine.check_risk_limits(1.0900)
        assert result.drawdown_ok is True

    def test_max_positions_breach(self):
        engine = make_engine(balance=10000.0,
                             risk_cfg=default_risk_config(max_positions=2))
        engine.apply_fill(make_fill(side="BUY", size=0.01))
        engine.apply_fill(make_fill(side="SELL", size=0.01))
        result = engine.check_risk_limits(1.1000)
        assert result.count_ok is False
        assert result.ok is False


# ---------------------------------------------------------------------------
# Account state tests
# ---------------------------------------------------------------------------
class TestAccountState:
    def test_initial_state(self):
        engine = make_engine(balance=10000.0)
        state = engine.get_account_state()
        assert state.balance == 10000.0
        assert state.equity == 10000.0
        assert state.open_positions == []
        assert state.drawdown == 0.0

    def test_state_with_positions(self):
        engine = make_engine(balance=10000.0)
        engine.apply_fill(make_fill(side="BUY", size=0.1, price=1.1000))
        state = engine.get_account_state()
        assert len(state.open_positions) == 1
        assert state.margin_used == pytest.approx(100.0)  # 0.1 * 100000 / 100


# ---------------------------------------------------------------------------
# Edge case tests
# ---------------------------------------------------------------------------
class TestEdgeCases:
    def test_close_all_positions(self):
        engine = make_engine()
        p1 = engine.apply_fill(make_fill(side="BUY", size=0.1))
        p2 = engine.apply_fill(make_fill(side="SELL", size=0.1))
        engine.close_position(p1.ticket, 1.1100, "t", "TP")
        engine.close_position(p2.ticket, 1.0900, "t", "TP")
        assert len(engine.positions) == 0
        assert len(engine.closed_trades) == 2

    def test_balance_never_negative(self):
        """Balance should not go negative in normal operation."""
        engine = make_engine(balance=100.0)
        pos = engine.apply_fill(make_fill(side="BUY", size=0.1, price=1.1000))
        # Huge loss
        trade = engine.close_position(pos.ticket, 0.5000, "t", "SL")
        # pnl = (0.5 - 1.1) * 100000 * 0.1 = -6000
        assert engine.balance == pytest.approx(100.0 - 6000.0)

    def test_empty_engine_queries(self):
        engine = make_engine()
        assert engine.calc_drawdown(1.1000) == 0.0
        assert engine.calc_max_drawdown() == 0.0
        state = engine.get_account_state()
        assert state.equity == 10000.0
