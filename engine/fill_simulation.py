"""
Step 3 — simulate_fill(): the single fill function shared by BOTH engines.

Per BACKTESTING_ENGINE_BUILD_PLAN.md (Step 3):
  - A MARKET order placed while the cursor is on bar N fills using bar N+1's
    OPEN price — never bar N's own close. This is the single enforcement point
    for no-look-ahead across the entire system.
  - Conditional orders (SL/TP on open positions, and pending limit/stop orders)
    fill INTRABAR at their triggering level once a bar is fully revealed. This
    is the Forex Tester "generate ticks by OHLC points" fidelity model: with
    only OHLC control points we know a level was crossed inside the bar but not
    the exact tick order, so we apply the CONSERVATIVE stop-first convention.
  - This module must not import from ReplayEngine or AlgoBacktestRunner. All
    fill/trigger decisions are pure functions of (order, bar) so they can be
    unit-tested in isolation and neither engine can bypass them.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Callable, List, Literal, Optional, Tuple

from state.replay_state import OHLCVBar

# ---------------------------------------------------------------------------
# Fill modes
# ---------------------------------------------------------------------------
# intrabar  : conditional orders fill at their triggering level within the
#             revealed bar (default; Forex Tester / MT5 "OHLC of M1" style).
# next_open : conditional orders fill at the NEXT bar's open (fast/approximate
#             legacy path; strictly deferred, never same-bar).
FillMode = Literal["intrabar", "next_open"]

# Pending order kinds. "STOP" orders trigger when price trades THROUGH the
# level (market-type, worse than current); "LIMIT" orders trigger when price
# reaches the level (limit-type, better than current). Fill is always at the
# level (at-or-better for limits, level for stops) — deterministic.
PendingKind = Literal["BUY_STOP", "SELL_STOP", "BUY_LIMIT", "SELL_LIMIT"]


@dataclass
class Order:
    """A market order submitted at bar N; fills against bar N+1."""
    side: str                                   # "BUY" | "SELL"
    size: float                                 # lots / units
    order_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    symbol: str = "EURUSD.m"
    strategy_id: str = ""
    tp_price: Optional[float] = None            # attached take-profit (intrabar)
    sl_price: Optional[float] = None            # attached stop-loss (intrabar)


@dataclass
class Fill:
    """The execution report produced by simulate_fill()."""
    order_id: str
    price: float
    size: float
    timestamp: str
    side: str
    symbol: str = "EURUSD.m"


class SlippageModel:
    """Optional slippage wrapper. Pass a Callable or subclass to simulate_fill."""

    def apply(self, price: float, side: str, size: float) -> float:
        return price


def simulate_fill(
    order: Order,
    next_bar: OHLCVBar,
    slippage_model: Optional[Callable] = None,
    spread_price: float = 0.0,
) -> Fill:
    """
    Fills `order` using `next_bar`'s OPEN price — never the bar the order was
    placed on. This is the ONLY market-entry fill path in the entire system.

    Bid/ask: a BUY pays ASK = open + spread; a SELL receives BID = open.
    (OHLC bars are bid-based; the spread is applied on the long entry so every
    round trip pays exactly one spread.)

    :param slippage_model: optional callable (price, side, size) -> adjusted price.
    :param spread_price: fixed spread in price units to apply on BUY fills.
    """
    bid = next_bar.open
    fill_price = bid + spread_price if order.side == "BUY" else bid
    if slippage_model is not None:
        try:
            fill_price = slippage_model(fill_price, order.side, order.size)
        except TypeError:
            fill_price = slippage_model.apply(fill_price, order.side, order.size)

    return Fill(
        order_id=order.order_id,
        price=float(fill_price),
        size=order.size,
        timestamp=next_bar.timestamp,
        side=order.side,
        symbol=next_bar.symbol,
    )


# ---------------------------------------------------------------------------
# Conservative intrabar resolution (Forex Tester "OHLC points" fidelity)
# ---------------------------------------------------------------------------
def resolve_position_exit(
    side: str,
    sl_price: Optional[float],
    tp_price: Optional[float],
    bar: OHLCVBar,
) -> Optional[Tuple[str, float]]:
    """
    Resolve whether an OPEN position is closed this bar by SL or TP.

    Uses the bar's full OHLC range (the bar is already revealed, so this is not
    look-ahead). When BOTH the stop and the take profit are crossed inside the
    same bar we cannot know their true tick order from OHLC alone, so we apply
    the CONSERVATIVE convention: the stop is assumed to fill FIRST (worst case).
    This matches MetaTrader 5 / Forex Tester OHLC-mode behaviour and avoids any
    optimism bias.

    :returns: (reason, fill_price) where reason in {"SL","TP"} and fill_price
        is the level (limit-type TP fills at level or better; stop fills at
        level). Returns None when neither level is touched this bar.
    """
    if side == "BUY":
        sl_hit = sl_price is not None and bar.low <= sl_price
        tp_hit = tp_price is not None and bar.high >= tp_price
    elif side == "SELL":
        sl_hit = sl_price is not None and bar.high >= sl_price
        tp_hit = tp_price is not None and bar.low <= tp_price
    else:
        return None

    if sl_hit and tp_hit:
        return ("SL", float(sl_price))      # stop-first (conservative)
    if tp_hit:
        return ("TP", float(tp_price))      # limit-type: at level
    if sl_hit:
        return ("SL", float(sl_price))
    return None


def resolve_pending_trigger(
    kind: PendingKind,
    level: float,
    bar: OHLCVBar,
) -> bool:
    """
    Whether a pending order triggers on the fully-revealed `bar`.

    Stop orders trigger when price trades through the level; limit orders when
    the level is touched. Returns True if this bar should fill the pending
    order at `level`.
    """
    if kind == "BUY_STOP":
        return bar.high >= level
    if kind == "BUY_LIMIT":
        return bar.low <= level
    if kind == "SELL_STOP":
        return bar.low <= level
    if kind == "SELL_LIMIT":
        return bar.high >= level
    return False
