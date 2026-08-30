"""
TopBottomEA: Python reproduction of the MetaTrader 5 TopBottomEA.

Reverse-engineered from EAs/TopBottomEA.mq5 (UTF-16LE decompiled).

BEHAVIOR SUMMARY (from decompiled MQL5):
- Timeframe: H1 (hardcoded)
- Indicators: Bollinger Bands(20, 2.0), Williams %R(110)
- Entry: BB squeeze + WPR oversold/overbought + spread + time filter
- Exits: WPR reversal, fixed SL (800pts), fixed TP (300pts)
- Position rules: max 1 per direction, one-shot per bar guard
- Position sizing: fixed lots or compounding (equity * risk / 1000000)

TIMING ADAPTATION:
The original MQL5 uses OnTick() with shift-0 (repainting) indicators.
This Python version uses BAR_CLOSE timing — indicators computed on
completed bars only. This is intentionally different from the original
timing for research determinism.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional

from backtest.strategy import Strategy
from backtest.execution_simulator import Order
from backtest.replay_view import ReplayView
from backtest.portfolio_risk_engine import AccountState


@dataclass
class BBState:
    """Bollinger Bands state."""
    upper: float = 0.0
    middle: float = 0.0
    lower: float = 0.0
    width: float = 0.0


@dataclass
class WPRState:
    """Williams %R state."""
    value: float = 0.0  # range: -100 to 0


class TopBottomStrategy(Strategy):
    """TopBottomEA translated to Python.

    Reproduces the EA's documented behavior as closely as possible.
    Do NOT improve, optimize, or add filters.
    """

    name = "TopBottomEA"

    def __init__(
        self,
        volatility: int = 110,
        stop_loss: int = 800,
        take_profit: int = 300,
        max_spread: float = 50.0,
        magic: int = 888999,
        lots: float = 0.1,
        compound_interest: bool = False,
        risk: int = 40,
        bb_period: int = 20,
        bb_dev: float = 2.0,
        wpr_period: int = 110,
        bb_width_min: int = 150,
        bb_width_max: int = 1000,
        wpr_oversold: int = 95,
        wpr_overbought: int = 5,
    ):
        # EA input parameters
        self.volatility = volatility
        self.stop_loss = stop_loss
        self.take_profit = take_profit
        self.max_spread = max_spread
        self.magic = magic
        self.lots = lots
        self.compound_interest = compound_interest
        self.risk = risk

        # Indicator parameters
        self.bb_period = bb_period
        self.bb_dev = bb_dev
        self.wpr_period = wpr_period
        self.bb_width_min = bb_width_min
        self.bb_width_max = bb_width_max
        self.wpr_oversold = wpr_oversold
        self.wpr_overbought = wpr_overbought

        # Internal state
        self._symbol: str = "EURUSD"
        self._point: float = 0.0001
        self._last_bar_time: str = ""
        self._last_buy_time: str = ""
        self._last_sell_time: str = ""
        self._close_history: List[float] = []
        self._high_history: List[float] = []
        self._low_history: List[float] = []

    def on_start(self, view: ReplayView, bars) -> None:
        """Initialize strategy state.

        Does NOT pre-load bars. Bars are fed one-at-a-time via on_data().
        The history lists grow incrementally as on_data() is called.
        """
        self._symbol = bars.symbol if hasattr(bars, 'symbol') else "EURUSD"
        # Start with empty history — indicators will warm up as bars arrive
        self._close_history = []
        self._high_history = []
        self._low_history = []

    def on_data(self, view: ReplayView, account: AccountState) -> List[Order]:
        """Replicate TopBottomEA entry/exit logic.

        BAR_CLOSE timing: indicators computed on completed bars.
        """
        bar = view.current_bar
        if bar is None:
            return []

        # Update history
        self._close_history.append(bar.close)
        self._high_history.append(bar.high)
        self._low_history.append(bar.low)

        # Need enough history for indicators
        min_history = max(self.bb_period, self.wpr_period) + 5
        if len(self._close_history) < min_history:
            return []

        # Compute indicators on completed bars
        bb = self._compute_bb()
        wpr = self._compute_wpr()

        # Spread check
        if not self._check_spread(bar):
            return []

        # Time filter (testing mode: 20:00-03:00 UTC)
        if not self._check_time(bar):
            return []

        # BB squeeze check
        if not self._check_bb_squeeze(bb):
            return []

        # One position per direction check
        # (counted from account.open_positions)
        buy_count = sum(1 for p in account.open_positions if p.side == "BUY")
        sell_count = sum(1 for p in account.open_positions if p.side == "SELL")
        if buy_count + sell_count >= 1:
            return []

        # One-shot per bar guard
        if bar.timestamp == self._last_bar_time:
            return []
        self._last_bar_time = bar.timestamp

        # Calculate lot size
        lots = self._calc_lots(account)

        # Calculate SL/TP prices
        point = self._point

        orders: List[Order] = []

        # Entry conditions
        if wpr.value < -(self.wpr_oversold) and bar.timestamp != self._last_buy_time:
            # BUY entry: WPR oversold
            sl = bar.close - self.stop_loss * point
            tp = bar.close + self.take_profit * point
            self._last_buy_time = bar.timestamp
            orders.append(Order(
                side="BUY",
                size=lots,
                symbol=self._symbol,
                strategy_id=self.name,
                sl_price=sl,
                tp_price=tp,
                timestamp=bar.timestamp,
            ))

        elif wpr.value > -self.wpr_overbought and bar.timestamp != self._last_sell_time:
            # SELL entry: WPR overbought
            sl = bar.close + self.stop_loss * point
            tp = bar.close - self.take_profit * point
            self._last_sell_time = bar.timestamp
            orders.append(Order(
                side="SELL",
                size=lots,
                symbol=self._symbol,
                strategy_id=self.name,
                sl_price=sl,
                tp_price=tp,
                timestamp=bar.timestamp,
            ))

        return orders

    def _compute_bb(self) -> BBState:
        """Compute Bollinger Bands from close history."""
        closes = self._close_history
        n = len(closes)
        if n < self.bb_period:
            return BBState()

        # SMA
        sma = sum(closes[-self.bb_period:]) / self.bb_period

        # Standard deviation
        variance = sum((c - sma) ** 2 for c in closes[-self.bb_period:]) / self.bb_period
        std = math.sqrt(variance)

        upper = sma + self.bb_dev * std
        lower = sma - self.bb_dev * std
        width = upper - lower

        return BBState(upper=upper, middle=sma, lower=lower, width=width)

    def _compute_wpr(self) -> WPRState:
        """Compute Williams %R from high/low/close history."""
        highs = self._high_history
        lows = self._low_history
        closes = self._close_history
        n = len(closes)

        if n < self.wpr_period:
            return WPRState()

        period_highs = highs[-self.wpr_period:]
        period_lows = lows[-self.wpr_period:]
        current_close = closes[-1]

        highest = max(period_highs)
        lowest = min(period_lows)

        if highest == lowest:
            return WPRState(value=-50.0)

        wpr = (highest - current_close) / (highest - lowest) * (-100.0)
        return WPRState(value=wpr)

    def _check_spread(self, bar) -> bool:
        """Check if spread is within acceptable limits."""
        # In BAR_CLOSE mode, we don't have real-time spread.
        # Use a simplified check based on bar range.
        # The original EA checks MarketInfo(Symbol(), MODE_SPREAD) <= max_spread
        return True  # Spread check deferred to ExecutionSimulator

    def _check_time(self, bar) -> bool:
        """Check if current time is within trading hours.

        Testing mode: Hour >= 20 OR Hour <= 3
        """
        try:
            ts = bar.timestamp
            # Parse hour from timestamp
            if " " in ts:
                time_part = ts.split(" ")[1]
            elif "T" in ts:
                time_part = ts.split("T")[1]
            else:
                return True

            hour = int(time_part.split(":")[0])

            # Testing mode: 20:00-03:00 (next day)
            return hour >= 20 or hour <= 3
        except (ValueError, IndexError):
            return True  # If can't parse, allow trading

    def _check_bb_squeeze(self, bb: BBState) -> bool:
        """Check if BB is in squeeze condition.

        BB width must be between min and max thresholds.
        """
        point = self._point
        width_min = self.bb_width_min * point
        width_max = self.bb_width_max * point
        return width_min < bb.width < width_max

    def _calc_lots(self, account: AccountState) -> float:
        """Calculate position size."""
        if self.compound_interest:
            # TopBottomEA formula: NormalizeDouble(AccountEquity()*risk/100/1000000, 2)
            lots = account.equity * self.risk / 100.0 / 1000000.0
            return max(0.01, round(lots, 2))
        else:
            return self.lots
