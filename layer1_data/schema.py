"""
Layer 1 — Data Ingestion: depth-agnostic order book schema
SRS refs: FR-1, FR-12

Deliberately does NOT hardcode "5 levels" (like IBKR L2) or any fixed depth
assumption. A single OrderBookLevel/OrderBookSnapshot pair represents L1
(one level, from Dukascopy/HistData today), L2 (aggregated depth, IBKR
later), or true L3/market-by-order (Databento/LOBSTER later) without any
structural change downstream. See DECISIONS.md 2026-07-08 entry and
capstone report Section 5 (Layer 1).
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional


class DataGranularity(str, Enum):
    L1_TOP_OF_BOOK = "L1"
    L2_AGGREGATED_DEPTH = "L2"
    L3_MARKET_BY_ORDER = "L3"


@dataclass
class OrderBookLevel:
    price: float
    size: float
    order_count: int | None = None   # None for L1/L2 (aggregated); populated for true L3


@dataclass
class OrderBookSnapshot:
    instrument: str
    timestamp: datetime
    granularity: DataGranularity
    bids: list[OrderBookLevel] = field(default_factory=list)
    asks: list[OrderBookLevel] = field(default_factory=list)
    source: str = "unknown"   # e.g. "dukascopy", "ibkr", "databento"
    spread: float = 0.0
    microprice: float = 0.0
    obi: float = 0.0

    def best_bid(self) -> OrderBookLevel | None:
        return self.bids[0] if self.bids else None

    def best_ask(self) -> OrderBookLevel | None:
        return self.asks[0] if self.asks else None

    def mid_price(self) -> float | None:
        bb, ba = self.best_bid(), self.best_ask()
        if bb and ba:
            return (bb.price + ba.price) / 2
        return None


@dataclass
class Tick:
    """A single price update — used for tick-integrity/gap-detection checks
    (see Reddit-sourced research finding: 'when there's momentum, 80% ticks
    are gone' — Layer 1 must validate, not blindly trust, incoming feeds)."""
    instrument: str
    timestamp: datetime
    bid: float
    ask: float
    source: str = "unknown"
    open_val: Optional[float] = None
    high_val: Optional[float] = None
    low_val: Optional[float] = None
    close_val: Optional[float] = None


def detect_gaps(ticks: list[Tick], max_gap_seconds: float = 5.0) -> list[tuple[Tick, Tick, float]]:
    """
    Returns (prev_tick, next_tick, gap_seconds) for any consecutive ticks
    whose timestamp gap exceeds max_gap_seconds — flags likely dropped data
    rather than silently trusting a lossy feed during high-momentum periods.
    """
    gaps = []
    for prev, nxt in zip(ticks, ticks[1:]):
        gap = (nxt.timestamp - prev.timestamp).total_seconds()
        if gap > max_gap_seconds:
            gaps.append((prev, nxt, gap))
    return gaps
