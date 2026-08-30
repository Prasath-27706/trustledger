"""
Phase B — per-symbol account costs & execution costs (Forex Tester parity).

Model:
  - Bid/Ask: charts and OHLC bars are BID-based (MT5 convention). A BUY opens
    at ASK (= bid + spread), a SELL opens at BID. Closing a BUY fills at BID,
    closing a SELL fills at ASK. Each round trip therefore pays exactly one
    spread.
  - Commission per lot (USD): applied on open, close, or both, proportional to
    the lots actually traded (partial closes are naturally covered).
  - Swap long/short (points): charged once per calendar day a position is held
    overnight (rollover), converted via the symbol point value.
  - Margin: used margin derived from lots, margin-per-lot, and leverage, in the
    margin currency (drives the profit chart's margin line).

This module is pure configuration + small helpers; the engine applies it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


def point_value(symbol: str) -> float:
    """Tick/point size for a symbol, in price units."""
    s = symbol.upper().replace(".M", "").replace(".STD", "")
    if "JPY" in s:
        return 0.01
    if any(x in s for x in ["US30", "US500", "US100", "UK100", "DE40", "JP225",
                            "NAS100", "SPX", "DAX", "FTSE"]):
        return 1.0
    if any(x in s for x in ["XAU", "GOLD", "XAG", "SILVER", "WTI", "OIL",
                            "BRENT"]):
        return 0.01
    return 0.0001


@dataclass
class AccountConfig:
    """Per-symbol trading conditions (Forex Tester Data Center properties)."""
    symbol: str = "EURUSD.m"
    point: Optional[float] = None          # auto-derived from symbol if None
    spread_points: float = 0.0             # fixed spread in points (bid<->ask)
    commission_per_lot_usd: float = 0.0    # broker commission per 1.0 lot
    apply_commission_on: str = "both"      # "open" | "close" | "both"
    swap_long_points: float = 0.0          # overnight swap for long, in points
    swap_short_points: float = 0.0         # overnight swap for short, in points
    lot_size: float = 0.0                  # contract units per lot (0 -> auto)
    leverage: float = 100.0
    margin_per_lot: float = 0.0            # margin per 1.0 lot (0 -> derived)
    margin_currency: str = "USD"

    def __post_init__(self) -> None:
        if self.point is None:
            self.point = point_value(self.symbol)

    @property
    def spread(self) -> float:
        """Spread in price units."""
        return self.spread_points * self.point

    @property
    def swap_long(self) -> float:
        return self.swap_long_points * self.point

    @property
    def swap_short(self) -> float:
        return self.swap_short_points * self.point

    def commission_open(self, lots: float) -> float:
        if self.apply_commission_on in ("open", "both"):
            return self.commission_per_lot_usd * lots
        return 0.0

    def commission_close(self, lots: float) -> float:
        if self.apply_commission_on in ("close", "both"):
            return self.commission_per_lot_usd * lots
        return 0.0

    def used_margin(self, open_lots_by_side: dict) -> float:
        """Used margin for a dict of {"BUY": lots, "SELL": lots}."""
        total = float(open_lots_by_side.get("BUY", 0.0)) + \
            float(open_lots_by_side.get("SELL", 0.0))
        per_lot = self.margin_per_lot
        if per_lot <= 0 and self.leverage > 0:
            notional_per_lot = self.lot_size if self.lot_size > 0 else 100000.0
            per_lot = notional_per_lot / self.leverage
        return total * per_lot
