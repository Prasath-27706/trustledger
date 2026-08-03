"""
Research Suite — Monte Carlo Simulator
Simulates randomized execution paths via bootstrap sampling to analyze risk of account ruin.
"""
import numpy as np
import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)


class MonteCarloSimulator:
    """
    Simulates thousands of alternative trade order sequences (bootstrapping)
    to calculate statistical risk profiles and peak-to-trough drawdowns.
    """
    def simulate(
        self,
        trade_pnls: List[float],
        num_simulations: int = 1000,
        target_drawdown_pct: float = 5.0,
        start_balance: float = 10000.0
    ) -> Dict[str, Any]:
        """
        Runs Monte Carlo simulations on backtest trade outcomes.
        Returns aggregate risk statistics.
        """
        if not trade_pnls:
            return {"error": "No trade outcomes provided to simulate."}

        n_trades = len(trade_pnls)
        final_balances = []
        max_drawdowns = []
        ruined_count = 0

        # Run bootstrap simulations
        for _ in range(num_simulations):
            # Bootstrap sample (sample with replacement)
            shuffled = np.random.choice(trade_pnls, size=n_trades, replace=True)
            
            # Construct equity curve
            balance = start_balance
            equity_curve = [balance]
            for pnl in shuffled:
                balance += pnl
                equity_curve.append(balance)

            final_balances.append(balance)

            # Calculate Max Drawdown for this path
            curve = np.array(equity_curve)
            peaks = np.maximum.accumulate(curve)
            drawdowns = (peaks - curve) / peaks * 100.0
            max_dd = np.max(drawdowns)
            max_drawdowns.append(max_dd)

            # Check if this simulation breached daily/total drawdown limit
            if max_dd >= target_drawdown_pct:
                ruined_count += 1

        # Calculate statistics
        final_balances = np.array(final_balances)
        max_drawdowns = np.array(max_drawdowns)

        risk_of_ruin = (ruined_count / num_simulations) * 100.0
        median_balance = float(np.median(final_balances))
        worst_case_balance = float(np.percentile(final_balances, 5))  # 5th percentile
        best_case_balance = float(np.percentile(final_balances, 95))   # 95th percentile
        avg_drawdown = float(np.mean(max_drawdowns))
        worst_drawdown = float(np.percentile(max_drawdowns, 95))      # 95th percentile drawdown

        return {
            "num_simulations": num_simulations,
            "target_drawdown_pct": target_drawdown_pct,
            "risk_of_ruin_pct": risk_of_ruin,
            "median_final_balance": median_balance,
            "worst_case_final_balance": worst_case_balance,
            "best_case_final_balance": best_case_balance,
            "avg_max_drawdown_pct": avg_drawdown,
            "95th_percentile_drawdown_pct": worst_drawdown
        }
