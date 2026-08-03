"""
Research Suite — Strategy Stress Tester
Evaluates strategy robustness under packet losses, expanded spreads, and slippage shocks.
"""
import random
import logging
from typing import List, Dict, Any
from layer1_data.schema import Tick
from .strategy import Strategy
from .backtester import BacktestEngine

logger = logging.getLogger(__name__)


class StressedBacktester(BacktestEngine):
    """
    Custom BacktestEngine that applies slippage offsets and spread expansion
    to simulate high-friction broker environments.
    """
    def __init__(self, initial_balance: float = 10000.0, slippage_offset: float = 0.0) -> None:
        super().__init__(initial_balance)
        self.slippage_offset = slippage_offset

    def _execute_signal(self, tick: Tick, signal: Dict[str, Any]) -> None:
        action = signal.get("action", "HOLD").upper()
        size = signal.get("size", 0.0)
        sl = signal.get("sl")
        tp = signal.get("tp")

        if action in ("BUY", "SELL"):
            # Apply slippage friction offset
            if action == "BUY":
                price = tick.ask + self.slippage_offset
                direction = 1
            else:
                price = tick.bid - self.slippage_offset
                direction = -1
            
            def calc_pnl(t_tick, ent_price=price, dir=direction, s_size=size):
                curr_price = t_tick.bid if dir == 1 else t_tick.ask
                return (curr_price - ent_price) * dir * s_size * 100000.0

            trade = {
                "instrument": tick.instrument,
                "entry_time": tick.timestamp,
                "direction": direction,
                "entry_price": price,
                "size": size,
                "sl": sl,
                "tp": tp,
                "unrealized_pnl": calc_pnl
            }
            self.open_trades.append(trade)
            
        elif action == "CLOSE":
            self._close_all(tick)


class StressTester:
    """
    Stress-tests alpha signals against physical, data, and broker execution hazards.
    """
    def run_stress_test(
        self,
        strategy: Strategy,
        ticks: List[Tick],
        slippage_offset: float = 0.0003,      # $30 per standard lot extra cost
        spread_expansion: float = 0.0002,     # Wider spreads (e.g. rollover)
        tick_drop_rate: float = 0.20          # 20% lost network packets
    ) -> Dict[str, Any]:
        """
        Executes stress tests and returns comparison metrics.
        """
        if not ticks:
            return {"error": "No historical tick inputs provided."}

        # 1. Apply data hazard: random packet drop + spread expansion
        stressed_ticks: List[Tick] = []
        for tick in ticks:
            # Simulate random network packet loss
            if random.random() < tick_drop_rate:
                continue

            # Simulate broker spread expansion
            stressed_ticks.append(
                Tick(
                    instrument=tick.instrument,
                    timestamp=tick.timestamp,
                    bid=tick.bid - (spread_expansion / 2.0),
                    ask=tick.ask + (spread_expansion / 2.0),
                    source=f"stressed_{tick.source}"
                )
            )

        if not stressed_ticks:
            return {"error": "All ticks dropped during stress test packet loss simulation."}

        # 2. Execute Stressed Backtest
        stressed_engine = StressedBacktester(initial_balance=10000.0, slippage_offset=slippage_offset)
        stressed_stats = stressed_engine.run(strategy, stressed_ticks)

        return {
            "initial_ticks_count": len(ticks),
            "stressed_ticks_count": len(stressed_ticks),
            "dropped_ticks_pct": (1.0 - len(stressed_ticks) / len(ticks)) * 100.0,
            "net_profit": stressed_stats["net_profit"],
            "total_trades": stressed_stats["total_trades"],
            "win_rate": stressed_stats["win_rate"],
            "sharpe_ratio": stressed_stats["sharpe_ratio"],
            "max_drawdown": stressed_stats["max_drawdown"]
        }
