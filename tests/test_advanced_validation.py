"""
Unit tests for Research Suite — Monte Carlo & Stress Testing
"""
import pytest
from datetime import datetime, timezone, timedelta
from layer1_data.schema import Tick
from research_suite.monte_carlo import MonteCarloSimulator
from research_suite.stress_tester import StressTester
from tests.test_research_suite import MACrossoverStrategy


def test_monte_carlo_simulator_metrics():
    """Verifies that MonteCarloSimulator calculates risk of ruin and confidence intervals correctly."""
    # Setup trade results: 4 wins, 2 losses
    trade_pnls = [200.0, -100.0, 150.0, -50.0, 300.0, 250.0]
    
    sim = MonteCarloSimulator()
    stats = sim.simulate(trade_pnls, num_simulations=100, target_drawdown_pct=2.0, start_balance=10000.0)

    assert stats["num_simulations"] == 100
    assert "risk_of_ruin_pct" in stats
    assert stats["median_final_balance"] > 10000.0
    assert stats["worst_case_final_balance"] <= stats["median_final_balance"]
    assert stats["best_case_final_balance"] >= stats["median_final_balance"]
    assert stats["avg_max_drawdown_pct"] >= 0.0


def test_stress_tester_run():
    """Verifies that StressTester executes historical backtests under data packet drops and spread shocks."""
    # Generate 15 ticks showing an upward and then downward trend
    base_time = datetime(2026, 7, 25, 10, 0, 0, tzinfo=timezone.utc)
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

    strategy = MACrossoverStrategy("ma_test_stress")
    tester = StressTester()
    
    # Run stress test dropping 20% of ticks and expanding spreads
    stats = tester.run_stress_test(
        strategy=strategy,
        ticks=ticks,
        slippage_offset=0.0002,
        spread_expansion=0.0001,
        tick_drop_rate=0.20
    )

    assert "initial_ticks_count" in stats
    assert "stressed_ticks_count" in stats
    assert stats["initial_ticks_count"] == 12
    assert stats["stressed_ticks_count"] <= 12
    assert "net_profit" in stats
    assert "sharpe_ratio" in stats
