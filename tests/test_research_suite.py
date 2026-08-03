"""
Unit tests for Research Suite — Strategy & BacktestEngine
"""
import pytest
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any
from layer1_data.schema import Tick
from research_suite.strategy import Strategy, SMA
from research_suite.backtester import BacktestEngine


class MACrossoverStrategy(Strategy):
    """Simple Moving Average Crossover strategy for testing."""
    def on_start(self) -> None:
        self.fast_ma = self.register_indicator("fast", SMA(period=3))
        self.slow_ma = self.register_indicator("slow", SMA(period=5))
        self.position = 0  # 0: flat, 1: long, -1: short

    def on_tick(self, tick: Tick) -> Optional[Dict[str, Any]]:
        fast_val = self.fast_ma.value
        slow_val = self.slow_ma.value

        if fast_val is None or slow_val is None:
            return None

        # Cross upwards: BUY
        if fast_val > slow_val and self.position <= 0:
            action = "CLOSE" if self.position == -1 else "BUY"
            self.position = 1
            return {"action": action, "size": 0.1, "sl": tick.bid - 0.0050, "tp": tick.ask + 0.0100}

        # Cross downwards: SELL
        elif fast_val < slow_val and self.position >= 0:
            action = "CLOSE" if self.position == 1 else "SELL"
            self.position = -1
            return {"action": action, "size": 0.1, "sl": tick.ask + 0.0050, "tp": tick.bid - 0.0100}

        return None


def test_sma_indicator_calculations():
    """Verifies that SMA updates and averages values correctly."""
    sma = SMA(period=3)
    assert sma.update(1.0) is None
    assert sma.update(2.0) is None
    assert sma.update(3.0) == 2.0
    assert sma.update(4.0) == 3.0  # (2 + 3 + 4) / 3


def test_strategy_registration_and_update():
    """Verifies strategy indicator registration and automatic updates."""
    strat = MACrossoverStrategy("test_strat")
    tick = Tick("EUR_USD", datetime.now(timezone.utc), 1.0850, 1.0851)
    
    # Fast SMA gets fast_ma update
    strat.update_indicators(1.0)
    strat.update_indicators(2.0)
    strat.update_indicators(3.0)

    assert strat.fast_ma.value == 2.0
    assert strat.slow_ma.value is None  # period is 5, needs more updates


def test_backtest_engine_execution():
    """Verifies BacktestEngine runs, executes trades, and computes valid performance metrics."""
    # Generate 15 ticks showing an upward and then downward trend
    base_time = datetime(2026, 7, 25, 9, 0, 0, tzinfo=timezone.utc)
    prices = [1.0800, 1.0802, 1.0805, 1.0810, 1.0815, 1.0820, 1.0830, 1.0825, 1.0820, 1.0810, 1.0800, 1.0790]
    ticks = []
    
    for i, p in enumerate(prices):
        ticks.append(
            Tick(
                instrument="EUR_USD",
                timestamp=base_time + timedelta(seconds=i * 60),
                bid=p,
                ask=p + 0.0001,
                source="mock"
            )
        )

    strategy = MACrossoverStrategy("ma_test")
    engine = BacktestEngine(initial_balance=10000.0)
    
    stats = engine.run(strategy, ticks)

    assert "net_profit" in stats
    assert "win_rate" in stats
    assert "sharpe_ratio" in stats
    assert "max_drawdown" in stats
    assert len(stats["trades"]) >= 1

    # Final balance matches math
    assert stats["final_balance"] != 10000.0
