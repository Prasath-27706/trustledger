"""
ExecutionSimulator: realistic order execution with spread, slippage, commission.

This is the ONLY component that receives next_bar (data[T+1]) — it receives
it as an explicit parameter from BacktestRunner, NOT through ReplayView.
Strategies and analytics never see next_bar.

Reuses pure functions from engine/fill_simulation.py:
  - simulate_fill() for market orders
  - resolve_position_exit() for SL/TP intrabar resolution
  - resolve_pending_trigger() for limit/stop pending orders

Architecture: Section 7 of PHASE10_BACKTEST_ENGINE_ARCHITECTURE.md (Rev 2).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Dict, List, Literal, Optional, Tuple

from state.replay_state import OHLCVBar

# ---------------------------------------------------------------------------
# Reuse existing fill functions (pure, testable, no engine coupling)
# ---------------------------------------------------------------------------
from engine.fill_simulation import (
    Order as _LegacyOrder,
    Fill as _LegacyFill,
    simulate_fill,
    resolve_position_exit,
    resolve_pending_trigger,
)

FillMode = Literal["intrabar", "next_open", "BAR_CLOSE"]
PendingKind = Literal["BUY_STOP", "SELL_STOP", "BUY_LIMIT", "SELL_LIMIT"]


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class ExecutionConfig:
    """Per-symbol execution parameters."""
    symbol: str = "EURUSD"
    point: float = 0.0001
    spread_points: float = 0.0
    commission_per_lot: float = 0.0
    commission_apply_on: str = "both"  # "open" | "close" | "both"
    swap_long_points: float = 0.0
    swap_short_points: float = 0.0
    lot_size: float = 100000.0
    leverage: float = 100.0
    min_lot: float = 0.01
    max_lot: float = 100.0
    lot_step: float = 0.01
    slippage_model: Optional[Callable] = None

    @property
    def spread_price(self) -> float:
        return self.spread_points * self.point

    def commission_open(self, lots: float) -> float:
        if self.commission_apply_on in ("open", "both"):
            return self.commission_per_lot * lots
        return 0.0

    def commission_close(self, lots: float) -> float:
        if self.commission_apply_on in ("close", "both"):
            return self.commission_per_lot * lots
        return 0.0

    def validate_lot_size(self, lots: float) -> float:
        """Clamp and round lot size to valid range."""
        lots = max(self.min_lot, min(self.max_lot, lots))
        if self.lot_step > 0:
            steps = round(lots / self.lot_step)
            lots = steps * self.lot_step
        return round(lots, 6)


@dataclass
class Order:
    """A trading order submitted by a strategy."""
    side: str  # "BUY" | "SELL"
    size: float
    order_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    symbol: str = "EURUSD"
    strategy_id: str = ""
    tp_price: Optional[float] = None
    sl_price: Optional[float] = None
    timestamp: Optional[str] = None


@dataclass
class Fill:
    """Execution report from a fill."""
    order_id: str
    price: float
    size: float
    timestamp: str
    side: str
    symbol: str = "EURUSD"
    commission: float = 0.0
    slippage: float = 0.0
    spread_cost: float = 0.0
    sl_price: Optional[float] = None
    tp_price: Optional[float] = None


@dataclass
class Position:
    """An open position."""
    ticket: int
    symbol: str
    side: str  # "BUY" | "SELL"
    size: float
    entry_price: float
    entry_time: str
    sl_price: Optional[float] = None
    tp_price: Optional[float] = None
    commission: float = 0.0
    strategy_id: str = ""


@dataclass
class ClosedTrade:
    """A completed trade record."""
    ticket: int
    symbol: str
    side: str
    size: float
    entry_price: float
    exit_price: float
    entry_time: str
    exit_time: str
    pnl: float
    commission: float
    swap: float
    reason: str  # "SL" | "TP" | "MANUAL" | "MARGIN_CALL"
    bars_held: int = 0


@dataclass
class PendingOrder:
    """A pending limit/stop order waiting to be triggered."""
    kind: PendingKind
    level: float
    size: float
    symbol: str = "EURUSD"
    order_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    strategy_id: str = ""
    tp_price: Optional[float] = None
    sl_price: Optional[float] = None


# ---------------------------------------------------------------------------
# ExecutionSimulator
# ---------------------------------------------------------------------------
class ExecutionSimulator:
    """Stateless execution simulator. All methods are pure functions.

    NOTE ON FUTURE DATA ACCESS:
    This is the ONLY component that receives next_bar (data[T+1]).
    It receives it as an explicit parameter from BacktestRunner, NOT
    through ReplayView. This is structural enforcement:
      - ReplayView has no peek_next()
      - Strategy/Signal/Analytics never see next_bar
      - BacktestRunner passes next_bar only to fill_market()
    """

    def __init__(self, config: ExecutionConfig) -> None:
        self.config = config

    # ------------------------------------------------------------------
    # Market order fills
    # ------------------------------------------------------------------
    def fill_market(self, order: Order, bar: OHLCVBar,
                    next_bar: OHLCVBar) -> Fill:
        """Fill market order at next bar's open with spread/slippage.

        Args:
            order: The order to fill
            bar: Current bar (for context)
            next_bar: Next bar (T+1) — ONLY source of future data

        Returns:
            Fill with execution price, commission, slippage, spread cost.
        """
        spread = self.config.spread_price

        # Reuse existing simulate_fill (already handles bid/ask)
        legacy_order = _LegacyOrder(
            side=order.side,
            size=order.size,
            order_id=order.order_id,
            symbol=order.symbol,
        )
        slippage_fn = self.config.slippage_model
        legacy_fill = simulate_fill(
            legacy_order, next_bar,
            slippage_model=slippage_fn,
            spread_price=spread,
        )

        # Calculate cost components
        mid_price = next_bar.open
        if order.side == "BUY":
            spread_cost = spread * order.size * self.config.lot_size
        else:
            spread_cost = 0.0  # seller receives bid, no spread cost on entry

        slippage_cost = 0.0
        if slippage_fn is not None:
            try:
                adjusted = slippage_fn(legacy_fill.price, order.side, order.size)
                slippage_cost = abs(adjusted - mid_price) * order.size * self.config.lot_size
            except (TypeError, AttributeError):
                pass

        commission = self.config.commission_open(order.size)

        return Fill(
            order_id=order.order_id,
            price=legacy_fill.price,
            size=order.size,
            timestamp=next_bar.timestamp,
            side=order.side,
            symbol=order.symbol,
            commission=commission,
            slippage=slippage_cost,
            spread_cost=spread_cost,
            sl_price=order.sl_price,
            tp_price=order.tp_price,
        )

    # ------------------------------------------------------------------
    # Pending order fills (limit / stop)
    # ------------------------------------------------------------------
    def fill_limit(self, order: PendingOrder, bar: OHLCVBar) -> Optional[Fill]:
        """Fill limit order if price reached within bar.

        For BUY_LIMIT: triggers if bar.low <= level
        For SELL_LIMIT: triggers if bar.high >= level
        """
        side = "BUY" if order.kind == "BUY_LIMIT" else "SELL"
        triggered = resolve_pending_trigger(order.kind, order.level, bar)
        if not triggered:
            return None

        fill_price = order.level
        commission = self.config.commission_open(order.size)

        return Fill(
            order_id=order.order_id,
            price=fill_price,
            size=order.size,
            timestamp=bar.timestamp,
            side=side,
            symbol=order.symbol,
            commission=commission,
            slippage=0.0,
            spread_cost=0.0,
        )

    def fill_stop(self, order: PendingOrder, bar: OHLCVBar) -> Optional[Fill]:
        """Fill stop order if price triggered within bar."""
        side = "BUY" if order.kind == "BUY_STOP" else "SELL"
        triggered = resolve_pending_trigger(order.kind, order.level, bar)
        if not triggered:
            return None

        fill_price = order.level
        commission = self.config.commission_open(order.size)

        return Fill(
            order_id=order.order_id,
            price=fill_price,
            size=order.size,
            timestamp=bar.timestamp,
            side=side,
            symbol=order.symbol,
            commission=commission,
            slippage=0.0,
            spread_cost=0.0,
        )

    # ------------------------------------------------------------------
    # SL/TP resolution (intrabar, conservative stop-first)
    # ------------------------------------------------------------------
    def resolve_sl_tp(self, position: Position, bar: OHLCVBar
                      ) -> Optional[Tuple[str, float]]:
        """Check if SL/TP hit within bar. Returns (reason, price) or None.

        Uses conservative stop-first convention: when both SL and TP are
        crossed within a single bar, SL fills first (worst case for trader).
        """
        return resolve_position_exit(
            position.side, position.sl_price, position.tp_price, bar
        )

    # ------------------------------------------------------------------
    # Price helpers
    # ------------------------------------------------------------------
    def apply_spread(self, mid_price: float, side: str) -> float:
        """Return bid or ask from mid price."""
        half = self.config.spread_price / 2.0
        if side == "BUY":
            return mid_price + half
        return mid_price - half

    def apply_slippage(self, price: float, side: str, size: float) -> float:
        """Apply slippage model if configured."""
        if self.config.slippage_model:
            try:
                return self.config.slippage_model(price, side, size)
            except (TypeError, AttributeError):
                return price
        return price

    def calc_commission(self, lots: float, event: str) -> float:
        """Calculate commission for open/close event."""
        if event == "open":
            return self.config.commission_open(lots)
        elif event == "close":
            return self.config.commission_close(lots)
        return 0.0

    def calc_swap(self, bars_held: int, side: str) -> float:
        """Calculate swap for overnight position.

        Swap is charged once per calendar day a position is held.
        Simplified: charge per 24 bars (assuming 1H bars).
        """
        days = bars_held // 24
        if days <= 0:
            return 0.0
        if side == "BUY":
            return days * self.config.swap_long_points * self.config.point
        else:
            return days * self.config.swap_short_points * self.config.point

    def calc_margin(self, lots: float) -> float:
        """Calculate required margin."""
        return lots * self.config.lot_size / self.config.leverage

    def validate_lot_size(self, lots: float) -> float:
        """Clamp and round lot size to valid range."""
        lots = max(self.config.min_lot, min(self.config.max_lot, lots))
        if self.config.lot_step > 0:
            steps = round(lots / self.config.lot_step)
            lots = steps * self.config.lot_step
        return round(lots, 6)
