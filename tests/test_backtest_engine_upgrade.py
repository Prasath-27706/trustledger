"""
Unit tests for the upgraded Backtesting & Replay Engine
Verifies P&L accuracy across forex/indices/metals, seek-backward rewind balance state restoration,
and dynamic custom Python strategy execution with expanded metrics (Sortino, Calmar, CAGR, etc.).
"""
import pytest
from datetime import datetime
from research_suite.backtest_engine import (
    Bar, Trade, execute_strategy_code, BaseStrategy, Portfolio,
    AlgoBacktestEngine, ManualBacktestEngine, _calc_pnl, compute_metrics
)

def test_pnl_calculations_by_instrument():
    """Verify correct contract size and pip value calculation for different asset classes."""
    # Forex: EURUSD (1 lot = 100,000 units, pip = 0.0001)
    # BUY entry 1.0800, exit 1.0850, size 1 lot -> profit = 0.0050 * 100000 * 1 = $500
    pnl_fx_buy = _calc_pnl("EURUSD.m", "BUY", 1.0800, 1.0850, 1.0)
    assert pnl_fx_buy == pytest.approx(500.0)

    # SELL entry 1.0850, exit 1.0800, size 0.1 lots -> profit = 0.0050 * 100000 * 0.1 = $50
    pnl_fx_sell = _calc_pnl("EURUSD.m", "SELL", 1.0850, 1.0800, 0.1)
    assert pnl_fx_sell == pytest.approx(50.0)

    # Index: US30 (1 lot = 1 unit, point value = 1.0)
    # BUY entry 39000, exit 39100, size 2.0 lots -> profit = 100 * 1.0 * 2.0 = $200
    pnl_idx = _calc_pnl("US30.std", "BUY", 39000.0, 39100.0, 2.0)
    assert pnl_idx == pytest.approx(200.0)

    # Gold: XAUUSD (1 lot = 100 units, tick = 0.01)
    # BUY entry 2300.00, exit 2310.00, size 0.5 lots -> profit = 10.0 * 100.0 * 0.5 = $500
    pnl_gold = _calc_pnl("XAUUSD.m", "BUY", 2300.00, 2310.00, 0.5)
    assert pnl_gold == pytest.approx(500.0)


def test_custom_python_strategy_execution():
    """Test dynamic strategy instantiation from Python code block string."""
    valid_code = """
class TestCustomStrategy(BaseStrategy):
    name = "Custom Momentum"
    description = "Buy when price increases"
    
    def on_start(self):
        self.prev = None
        
    def on_bar(self, bar, history, portfolio):
        if self.prev is not None and bar.close > self.prev:
            if not portfolio.open_trades:
                portfolio.buy(lot=0.01, tp_pips=100, sl_pips=50)
        self.prev = bar.close
        
    def on_stop(self):
        pass
    """
    strategy = execute_strategy_code(valid_code)
    assert strategy is not None
    assert strategy.name == "Custom Momentum"
    assert strategy.description == "Buy when price increases"
    assert isinstance(strategy, BaseStrategy)

    # Invalid code with syntax error
    invalid_code = """
class InvalidStrategy(BaseStrategy)
    def on_start(self):
        pass
    """
    with pytest.raises(ValueError) as exc:
        execute_strategy_code(invalid_code)
    assert "Syntax error" in str(exc.value)

    # Code without subclassing BaseStrategy
    no_subclass_code = """
class RandomClass:
    pass
    """
    with pytest.raises(ValueError) as exc:
        execute_strategy_code(no_subclass_code)
    assert "No class inheriting BaseStrategy" in str(exc.value)


def test_algo_engine_custom_strategy_and_metrics():
    """Test running AlgoBacktestEngine with a custom strategy class and verifying advanced metrics."""
    bars = [
        Bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805, 100.0, "EURUSD.m"),
        Bar("2026-08-01 10:01:00", 1.0805, 1.0820, 1.0800, 1.0815, 100.0, "EURUSD.m"),
        Bar("2026-08-01 10:02:00", 1.0815, 1.0830, 1.0810, 1.0825, 100.0, "EURUSD.m"),
        Bar("2026-08-01 10:03:00", 1.0825, 1.0840, 1.0820, 1.0835, 100.0, "EURUSD.m"),
    ]

    class MockTrendStrategy(BaseStrategy):
        name = "Mock Trend"
        def on_start(self): pass
        def on_bar(self, bar, history, portfolio):
            if len(history) == 2:
                # Buy on second bar
                portfolio.buy(lot=0.1, tp_pips=20, sl_pips=10)
        def on_stop(self): pass

    engine = AlgoBacktestEngine(initial_balance=1000.0, use_pipeline=False)
    result = engine.run(bars, strategy=MockTrendStrategy())

    assert result.initial_balance == 1000.0
    assert result.total_bars == 4
    assert len(result.trades) == 1
    
    trade = result.trades[0]
    assert trade["side"] == "BUY"
    assert trade["volume"] == 0.1
    assert trade["entry_price"] == 1.0815
    assert trade["exit_price"] == 1.0835  # Closed at the end of the last bar
    # Exit price diff = 1.0835 - 1.0815 = 0.0020 (20 pips)
    # 0.0020 * 100,000 * 0.1 = $20.00 profit
    assert trade["pnl"] == pytest.approx(20.00)
    assert result.final_balance == pytest.approx(1020.00)
    assert result.total_pnl == pytest.approx(20.00)
    
    # Check that new metrics are included and correctly computed
    assert "sortino_ratio" in result.__dict__
    assert "calmar_ratio" in result.__dict__
    assert "cagr" in result.__dict__
    assert "avg_hold_bars" in result.__dict__
    assert "monthly_returns" in result.__dict__
    assert result.avg_hold_bars == 2.0  # entered at bar index 1, closed at bar index 3 (3 - 1 = 2)


def test_manual_replay_seek_and_rewind():
    """Verify ManualBacktestEngine correctly rolls back trades and account balance on rewind (seek backward)."""
    bars = [
        Bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805, 100.0, "EURUSD.m"),
        Bar("2026-08-01 10:01:00", 1.0805, 1.0820, 1.0800, 1.0815, 100.0, "EURUSD.m"),
        Bar("2026-08-01 10:02:00", 1.0815, 1.0830, 1.0810, 1.0825, 100.0, "EURUSD.m"),
        Bar("2026-08-01 10:03:00", 1.0825, 1.0840, 1.0820, 1.0835, 100.0, "EURUSD.m"),
    ]

    engine = ManualBacktestEngine(initial_balance=10000.0, pipeline_enabled=False)
    engine.load_bars(bars)

    # Step through first two bars (idx 0 and idx 1)
    engine.advance_bar() # bar idx 0
    engine.advance_bar() # bar idx 1
    state = engine.get_state()
    assert state["bar_index"] == 1
    assert state["balance"] == 10000.0

    # Place a trade at bar idx 1
    res = engine.place_order(side="BUY", volume=1.0)
    assert res["status"] == "success"
    ticket = res["ticket"]
    assert len(engine.open_trades) == 1

    # Advance to bar idx 2, and close it
    engine.advance_bar() # bar idx 2 (price 1.0825)
    # price change = 1.0825 - 1.0815 = 0.0010 (10 pips) -> profit = $100
    close_res = engine.close_position(ticket)
    assert close_res["status"] == "success"
    assert close_res["pnl"] == pytest.approx(100.0)
    assert engine.balance == pytest.approx(10100.0)
    assert len(engine.open_trades) == 0
    assert len(engine.trades) == 1

    # Advance to bar idx 3
    engine.advance_bar() # bar idx 3
    assert engine.current_bar_idx == 3

    # Now seek (rewind) back to bar idx 1
    engine.seek(1)
    state_after_rewind = engine.get_state()
    assert state_after_rewind["bar_index"] == 1
    # Check that balance has reverted back to $10,000.0 (pre-trade exit)
    assert state_after_rewind["balance"] == 10000.0
    # Check that closed trades entered/exited after bar index 1 are deleted/reverted
    assert len(engine.trades) == 0
    assert len(engine.open_trades) == 0
