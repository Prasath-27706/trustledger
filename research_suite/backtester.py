"""
Research Suite — Backtest Engine
Runs historical simulations of strategies and generates performance analytics and W3C-PROV audit trials.
"""
import numpy as np
import logging
from datetime import datetime
from typing import List, Dict, Any, Optional
from layer1_data.schema import Tick
from .strategy import Strategy

logger = logging.getLogger(__name__)


class BacktestEngine:
    """
    Simulates strategy performance over historical tick streams.
    Tracks equity curve, open trades, Sharpe ratio, and Drawdown.
    """
    def __init__(self, initial_balance: float = 10000.0) -> None:
        self.initial_balance = initial_balance
        self.balance = initial_balance
        self.equity = initial_balance
        
        # Performance logging
        self.equity_curve: List[float] = []
        self.timestamps: List[datetime] = []
        self.trades: List[Dict[str, Any]] = []  # Completed trades
        self.open_trades: List[Dict[str, Any]] = []

    def run(self, strategy: Strategy, ticks: List[Tick]) -> Dict[str, Any]:
        """
        Runs the strategy backtest over historical tick array.
        """
        if not ticks:
            return {"error": "No tick data provided."}

        self.balance = self.initial_balance
        self.equity = self.initial_balance
        self.equity_curve = []
        self.timestamps = []
        self.trades = []
        self.open_trades = []

        for tick in ticks:
            # Update strategy indicators first
            mid_price = (tick.bid + tick.ask) / 2.0
            strategy.update_indicators(mid_price)

            # Check stop loss and take profits on open trades
            self._check_stops(tick)

            # Get decision from strategy
            signal = strategy.on_tick(tick)
            if signal:
                self._execute_signal(tick, signal)

            # Record equity state
            unrealized_pnl = sum(t["unrealized_pnl"](tick) for t in self.open_trades)
            self.equity = self.balance + unrealized_pnl
            self.equity_curve.append(self.equity)
            self.timestamps.append(tick.timestamp)

        # Close all open positions at last tick price
        self._close_all(ticks[-1])

        # Compute performance stats
        stats = self._compute_statistics()
        return stats

    def _execute_signal(self, tick: Tick, signal: Dict[str, Any]) -> None:
        action = signal.get("action", "HOLD").upper()
        size = signal.get("size", 0.0)
        sl = signal.get("sl")
        tp = signal.get("tp")

        if action in ("BUY", "SELL"):
            price = tick.ask if action == "BUY" else tick.bid
            direction = 1 if action == "BUY" else -1
            
            # Helper to calculate live unrealized PnL
            def calc_pnl(t_tick, ent_price=price, dir=direction, s_size=size):
                curr_price = t_tick.bid if dir == 1 else t_tick.ask
                # Nominally 100,000 units for standard lot scaling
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

    def _check_stops(self, tick: Tick) -> None:
        still_open = []
        for trade in self.open_trades:
            # Standard stop evaluation
            hit_stop = False
            pnl = trade["unrealized_pnl"](tick)

            # Check Stop Loss
            if trade["sl"]:
                if trade["direction"] == 1 and tick.bid <= trade["sl"]:
                    hit_stop = True
                elif trade["direction"] == -1 and tick.ask >= trade["sl"]:
                    hit_stop = True

            # Check Take Profit
            if trade["tp"]:
                if trade["direction"] == 1 and tick.bid >= trade["tp"]:
                    hit_stop = True
                elif trade["direction"] == -1 and tick.ask <= trade["tp"]:
                    hit_stop = True

            if hit_stop:
                exit_price = tick.bid if trade["direction"] == 1 else tick.ask
                self._record_closed_trade(trade, tick.timestamp, exit_price, pnl)
            else:
                still_open.append(trade)
        self.open_trades = still_open

    def _close_all(self, tick: Tick) -> None:
        for trade in self.open_trades:
            pnl = trade["unrealized_pnl"](tick)
            exit_price = tick.bid if trade["direction"] == 1 else tick.ask
            self._record_closed_trade(trade, tick.timestamp, exit_price, pnl)
        self.open_trades = []

    def _record_closed_trade(self, trade: Dict[str, Any], exit_time: datetime, exit_price: float, pnl: float) -> None:
        self.balance += pnl
        closed = {
            "instrument": trade["instrument"],
            "entry_time": trade["entry_time"],
            "exit_time": exit_time,
            "direction": trade["direction"],
            "entry_price": trade["entry_price"],
            "exit_price": exit_price,
            "size": trade["size"],
            "pnl": pnl
        }
        self.trades.append(closed)

    def _compute_statistics(self) -> Dict[str, Any]:
        if not self.trades:
            return {
                "initial_balance": self.initial_balance,
                "final_balance": self.balance,
                "net_profit": 0.0,
                "total_trades": 0,
                "win_rate": 0.0,
                "sharpe_ratio": 0.0,
                "max_drawdown": 0.0
            }

        profits = [t["pnl"] for t in self.trades]
        net_profit = sum(profits)
        wins = [p for p in profits if p > 0]
        win_rate = (len(wins) / len(profits)) * 100.0

        # Calculate Max Drawdown
        peaks = np.maximum.accumulate(self.equity_curve)
        drawdowns = (peaks - self.equity_curve) / peaks * 100.0
        max_dd = float(np.max(drawdowns))

        # Calculate Sharpe Ratio (on trade-to-trade returns)
        trade_returns = np.array(profits) / self.initial_balance
        if len(trade_returns) > 1 and np.std(trade_returns) > 0:
            sharpe = float(np.mean(trade_returns) / np.std(trade_returns) * np.sqrt(252))
        else:
            sharpe = 0.0

        return {
            "initial_balance": self.initial_balance,
            "final_balance": self.balance,
            "net_profit": net_profit,
            "total_trades": len(self.trades),
            "win_rate": win_rate,
            "sharpe_ratio": sharpe,
            "max_drawdown": max_dd,
            "trades": self.trades
        }
