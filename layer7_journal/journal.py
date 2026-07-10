"""
Layer 7 — Trade Journal & Behavioral Analytics
SRS refs: FR-11; capstone report Section 5.7

Logs every trade (algorithmic or discretionary) and exposes discretionary
trades to Layer 4 as an implicit signal source ("discretionary:<trader>"),
so the trader's own judgement earns a live, regime-conditioned trust score
exactly like any algorithmic strategy — this is the diagnostic gap
TradeZella reviewers flagged as missing (Section 3.1 of the capstone report).
"""
from dataclasses import dataclass, field
from datetime import datetime
from layer3_regime.classifier import Regime


@dataclass
class TradeRecord:
    account_id: str
    instrument: str
    strategy_id: str          # e.g. "discretionary:prasath" or an algo strategy id
    regime: Regime
    entry_price: float
    exit_price: float | None
    size: float
    opened_at: datetime
    closed_at: datetime | None = None
    outcome_won: bool | None = None   # set on close
    notes: str = ""


DISCRETIONARY_PREFIX = "discretionary:"


class TradeJournal:
    def __init__(self):
        self._trades: list[TradeRecord] = []

    def log_trade(self, trade: TradeRecord) -> None:
        self._trades.append(trade)

    def close_trade(self, trade: TradeRecord, exit_price: float, closed_at: datetime) -> None:
        trade.exit_price = exit_price
        trade.closed_at = closed_at
        trade.outcome_won = exit_price > trade.entry_price  # TODO: handle short positions properly

    def discretionary_trades(self, trader_label: str = "prasath") -> list[TradeRecord]:
        prefix = f"{DISCRETIONARY_PREFIX}{trader_label}"
        return [t for t in self._trades if t.strategy_id == prefix]

    def win_rate(self, strategy_id: str) -> float | None:
        closed = [t for t in self._trades if t.strategy_id == strategy_id and t.outcome_won is not None]
        if not closed:
            return None
        return sum(1 for t in closed if t.outcome_won) / len(closed)

    def feed_calibration_engine(self, calibration_engine) -> None:
        """
        Pushes every closed trade's outcome into Layer 4, including
        discretionary trades — this is the one integration line that makes
        Section 5.7's design decision real rather than aspirational.
        """
        for t in self._trades:
            if t.outcome_won is not None:
                # stated_confidence placeholder: replace with the trust
                # score the system actually showed the trader at entry time.
                calibration_engine.record_outcome(t.strategy_id, t.regime, stated_confidence=0.5, won=t.outcome_won)
