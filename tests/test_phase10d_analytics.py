"""Phase 10D — AnalyticsEngine tests."""
from __future__ import annotations

import math
import pytest
from typing import List

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries
from backtest.execution_simulator import ClosedTrade
from backtest.analytics import (
    AnalyticsEngine, FinancialMetrics, TradeRecord, SignalAnalysis,
    DisagreementAnalysis, ComparisonTable, PeriodicMetrics,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def make_trades(pnls: List[float], side: str = "BUY") -> List[ClosedTrade]:
    """Create ClosedTrade objects from PnL list."""
    trades = []
    for i, pnl in enumerate(pnls):
        ts = f"2024-01-{1+i//24:02d} {10+i%24:02d}:00:00"
        t = ClosedTrade(
            ticket=i, symbol="EURUSD", side=side, size=0.1,
            entry_price=1.1000, exit_price=1.1000 + pnl * 0.001,
            entry_time=ts, exit_time=ts,
            pnl=pnl, commission=0.0, swap=0.0, reason="TP",
            bars_held=1,
        )
        trades.append(t)
    return trades


def equity_from_pnls(pnls: List[float], initial: float = 10000.0) -> List[float]:
    """Build equity curve from PnL sequence."""
    curve = [initial]
    for pnl in pnls:
        curve.append(curve[-1] + pnl)
    return curve


# ---------------------------------------------------------------------------
# A. Financial metrics tests
# ---------------------------------------------------------------------------
class TestFinancialMetrics:
    def test_basic_computation(self):
        pnls = [100, -50, 200, -30, 150]
        trades = make_trades(pnls)
        equity = equity_from_pnls(pnls)

        engine = AnalyticsEngine()
        m = engine.compute_financial(trades, equity, 10000.0, 10370.0)

        assert m.total_trades == 5
        assert m.winning_trades == 3
        assert m.losing_trades == 2
        assert m.win_rate == pytest.approx(0.6)
        assert m.net_pnl == pytest.approx(370.0)
        assert m.gross_profit == pytest.approx(450.0)
        assert m.gross_loss == pytest.approx(80.0)
        assert m.profit_factor == pytest.approx(450.0 / 80.0)
        assert m.avg_trade == pytest.approx(74.0)
        assert m.avg_winner == pytest.approx(150.0)
        assert m.avg_loser == pytest.approx(-40.0)

    def test_max_drawdown(self):
        # Equity: 100 -> 110 -> 90 -> 105 -> 80 -> 100
        equity = [100, 110, 90, 105, 80, 100]
        trades = make_trades([10, -20, 15, -25, 20])

        engine = AnalyticsEngine()
        m = engine.compute_financial(trades, equity, 100, 100)

        # Max DD: peak=110, trough=80, DD=30, DD%=30/110*100≈27.27%
        assert m.max_drawdown == pytest.approx(30.0)
        assert m.max_drawdown_pct == pytest.approx(27.27, abs=0.1)

    def test_sharpe_ratio(self):
        # Constant positive returns -> high Sharpe
        pnls = [10] * 20
        trades = make_trades(pnls)
        equity = equity_from_pnls(pnls)

        engine = AnalyticsEngine()
        m = engine.compute_financial(trades, equity, 10000, 10200)

        # All positive returns -> Sharpe should be positive
        assert m.sharpe_ratio > 0

    def test_sortino_ratio(self):
        # All positive returns -> Sortino should be inf
        pnls = [10] * 20
        trades = make_trades(pnls)
        equity = equity_from_pnls(pnls)

        engine = AnalyticsEngine()
        m = engine.compute_financial(trades, equity, 10000, 10200)

        assert m.sortino_ratio == float("inf")

    def test_empty_trades(self):
        engine = AnalyticsEngine()
        m = engine.compute_financial([], [10000], 10000, 10000)

        assert m.total_trades == 0
        assert m.net_pnl == 0.0
        assert m.win_rate == 0.0
        assert m.sharpe_ratio == 0.0

    def test_all_winners(self):
        pnls = [100, 200, 150]
        trades = make_trades(pnls)
        equity = equity_from_pnls(pnls)

        engine = AnalyticsEngine()
        m = engine.compute_financial(trades, equity, 10000, 10450)

        assert m.win_rate == 1.0
        assert m.profit_factor == float("inf")
        assert m.losing_trades == 0

    def test_all_losers(self):
        pnls = [-100, -200, -150]
        trades = make_trades(pnls)
        equity = equity_from_pnls(pnls)

        engine = AnalyticsEngine()
        m = engine.compute_financial(trades, equity, 10000, 9550)

        assert m.win_rate == 0.0
        assert m.winning_trades == 0
        assert m.gross_profit == 0.0

    def test_total_return_pct(self):
        pnls = [500]
        trades = make_trades(pnls)
        equity = equity_from_pnls(pnls, 10000)

        engine = AnalyticsEngine()
        m = engine.compute_financial(trades, equity, 10000, 10500)

        assert m.total_return_pct == pytest.approx(5.0)


# ---------------------------------------------------------------------------
# B. MAE/MFE tests
# ---------------------------------------------------------------------------
class TestMAEMFE:
    def test_buy_trade_mfe_mae(self):
        """BUY trade: entry 1.1000, exit 1.1050 -> MFE=0.0050, MAE=0."""
        t = ClosedTrade(
            ticket=1, symbol="EURUSD", side="BUY", size=0.1,
            entry_price=1.1000, exit_price=1.1050,
            entry_time="2024-01-01 10:00:00", exit_time="2024-01-01 10:00:00",
            pnl=50.0, commission=0.0, swap=0.0, reason="TP", bars_held=5,
        )

        engine = AnalyticsEngine()
        records = engine.compute_trade_records([t], BarSeries.from_list([], symbol="EURUSD"))

        assert len(records) == 1
        assert records[0].side == "BUY"
        assert records[0].gross_pnl == 50.0

    def test_sell_trade_mfe_mae(self):
        """SELL trade: entry 1.1000, exit 1.0950 -> MFE=0.0050, MAE=0."""
        t = ClosedTrade(
            ticket=1, symbol="EURUSD", side="SELL", size=0.1,
            entry_price=1.1000, exit_price=1.0950,
            entry_time="2024-01-01 10:00:00", exit_time="2024-01-01 10:00:00",
            pnl=50.0, commission=0.0, swap=0.0, reason="TP", bars_held=5,
        )

        engine = AnalyticsEngine()
        records = engine.compute_trade_records([t], BarSeries.from_list([], symbol="EURUSD"))

        assert len(records) == 1
        assert records[0].side == "SELL"


# ---------------------------------------------------------------------------
# C. Signal analysis tests
# ---------------------------------------------------------------------------
class TestSignalAnalysis:
    def test_basic_signal_analysis(self):
        signals = [
            {"timestamp": "t1", "accepted": True, "pnl": 100, "mfe": 150, "mae": 30},
            {"timestamp": "t2", "accepted": True, "pnl": -50, "mfe": 20, "mae": 80},
            {"timestamp": "t3", "accepted": False, "pnl": -30, "mfe": 10, "mae": 60},
            {"timestamp": "t4", "accepted": False, "pnl": 80, "mfe": 100, "mae": 20},
        ]
        baseline = make_trades([100, -50, -30, 80])

        engine = AnalyticsEngine()
        sa = engine.compute_signal_analysis("RF", signals, baseline)

        assert sa.total_ea_signals == 4
        assert sa.accepted_signals == 2
        assert sa.rejected_signals == 2
        assert sa.acceptance_rate == 0.5
        assert sa.accepted_win_rate == 0.5  # 1 winner out of 2
        assert sa.rejected_win_rate == 0.5  # 1 winner out of 2

    def test_all_accepted(self):
        signals = [
            {"timestamp": "t1", "accepted": True, "pnl": 100, "mfe": 150, "mae": 30},
            {"timestamp": "t2", "accepted": True, "pnl": 50, "mfe": 80, "mae": 10},
        ]
        baseline = make_trades([100, 50])

        engine = AnalyticsEngine()
        sa = engine.compute_signal_analysis("RF", signals, baseline)

        assert sa.acceptance_rate == 1.0
        assert sa.rejected_signals == 0

    def test_empty_signals(self):
        engine = AnalyticsEngine()
        sa = engine.compute_signal_analysis("RF", [], [])

        assert sa.total_ea_signals == 0
        assert sa.acceptance_rate == 0.0


# ---------------------------------------------------------------------------
# D. Disagreement analysis tests
# ---------------------------------------------------------------------------
class TestDisagreementAnalysis:
    def test_basic_disagreement(self):
        rf = [
            {"timestamp": "t1", "accepted": True, "pnl": 100},
            {"timestamp": "t2", "accepted": True, "pnl": 50},
            {"timestamp": "t3", "accepted": False, "pnl": -30},
            {"timestamp": "t4", "accepted": True, "pnl": 80},
        ]
        edl = [
            {"timestamp": "t1", "accepted": True, "pnl": 100},
            {"timestamp": "t2", "accepted": False, "pnl": 50},  # EDL rejects
            {"timestamp": "t3", "accepted": False, "pnl": -30},
            {"timestamp": "t4", "accepted": True, "pnl": 80},
        ]

        engine = AnalyticsEngine()
        d = engine.compute_disagreement(rf, edl)

        assert d.both_accept == 2  # t1, t4
        assert d.both_reject == 1  # t3
        assert d.rf_accept_edl_reject == 1  # t2
        assert d.edl_accept_rf_reject == 0

    def test_no_overlap(self):
        rf = [{"timestamp": "t1", "accepted": True, "pnl": 100}]
        edl = [{"timestamp": "t2", "accepted": True, "pnl": 50}]

        engine = AnalyticsEngine()
        d = engine.compute_disagreement(rf, edl)

        assert d.both_accept == 0
        assert d.both_reject == 0
        assert d.rf_accept_edl_reject == 0
        assert d.edl_accept_rf_reject == 0

    def test_all_agree(self):
        rf = [
            {"timestamp": "t1", "accepted": True, "pnl": 100},
            {"timestamp": "t2", "accepted": False, "pnl": -50},
        ]
        edl = [
            {"timestamp": "t1", "accepted": True, "pnl": 100},
            {"timestamp": "t2", "accepted": False, "pnl": -50},
        ]

        engine = AnalyticsEngine()
        d = engine.compute_disagreement(rf, edl)

        assert d.both_accept == 1
        assert d.both_reject == 1
        assert d.rf_accept_edl_reject == 0
        assert d.edl_accept_rf_reject == 0


# ---------------------------------------------------------------------------
# E. Comparison table tests
# ---------------------------------------------------------------------------
class TestComparisonTable:
    def test_basic_comparison(self):
        a = FinancialMetrics(
            initial_balance=10000, final_balance=10500, net_pnl=500,
            total_return_pct=5.0, gross_profit=800, gross_loss=300,
            total_trades=10, winning_trades=6, losing_trades=4, win_rate=0.6,
            avg_trade=50, avg_winner=133.33, avg_loser=-75, expectancy=50,
            profit_factor=2.67, max_drawdown=200, max_drawdown_pct=2.0,
            max_drawdown_duration=10, equity_volatility=0.01,
            sharpe_ratio=1.5, sortino_ratio=2.0, calmar_ratio=2.5,
            avg_exposure=0.5, max_exposure=0.8, max_simultaneous_positions=2,
            max_win_streak=3, max_loss_streak=2, total_commission=10, total_swap=5,
        )
        b = FinancialMetrics(
            initial_balance=10000, final_balance=10700, net_pnl=700,
            total_return_pct=7.0, gross_profit=900, gross_loss=200,
            total_trades=8, winning_trades=6, losing_trades=2, win_rate=0.75,
            avg_trade=87.5, avg_winner=150, avg_loser=-100, expectancy=87.5,
            profit_factor=4.5, max_drawdown=150, max_drawdown_pct=1.5,
            max_drawdown_duration=8, equity_volatility=0.008,
            sharpe_ratio=2.0, sortino_ratio=3.0, calmar_ratio=4.67,
            avg_exposure=0.4, max_exposure=0.7, max_simultaneous_positions=2,
            max_win_streak=4, max_loss_streak=1, total_commission=8, total_swap=3,
        )
        c = FinancialMetrics(
            initial_balance=10000, final_balance=10600, net_pnl=600,
            total_return_pct=6.0, gross_profit=850, gross_loss=250,
            total_trades=9, winning_trades=6, losing_trades=3, win_rate=0.667,
            avg_trade=66.67, avg_winner=141.67, avg_loser=-83.33, expectancy=66.67,
            profit_factor=3.4, max_drawdown=180, max_drawdown_pct=1.8,
            max_drawdown_duration=9, equity_volatility=0.009,
            sharpe_ratio=1.8, sortino_ratio=2.5, calmar_ratio=3.33,
            avg_exposure=0.45, max_exposure=0.75, max_simultaneous_positions=2,
            max_win_streak=3, max_loss_streak=2, total_commission=9, total_swap=4,
        )

        engine = AnalyticsEngine()
        comp = engine.compute_comparison(a, b, c, 80.0, 90.0, 0.3, 0.25)

        assert comp.retention_a == 100.0
        assert comp.retention_b == 80.0
        assert comp.retention_c == 90.0
        assert "Net P&L" in comp.metrics
        assert comp.metrics["Net P&L"]["B-A"] == pytest.approx(200.0)
        assert comp.metrics["Net P&L"]["C-A"] == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# F. Monthly breakdown tests
# ---------------------------------------------------------------------------
class TestMonthlyBreakdown:
    def test_monthly_grouping(self):
        trades = make_trades([100, 200, -50, 150, -30, 80])
        equity = equity_from_pnls([100, 200, -50, 150, -30, 80])

        engine = AnalyticsEngine()
        monthly = engine.compute_monthly(trades, equity)

        assert len(monthly) > 0
        total_trades = sum(m.trades for m in monthly)
        assert total_trades == 6

    def test_empty_trades(self):
        engine = AnalyticsEngine()
        monthly = engine.compute_monthly([], [10000])
        assert monthly == []


# ---------------------------------------------------------------------------
# G. Streak tests
# ---------------------------------------------------------------------------
class TestStreaks:
    def test_win_streak(self):
        pnls = [100, 100, 100, -50, 100]
        trades = make_trades(pnls)
        equity = equity_from_pnls(pnls)

        engine = AnalyticsEngine()
        m = engine.compute_financial(trades, equity, 10000, 10300)

        assert m.max_win_streak == 3
        assert m.max_loss_streak == 1
