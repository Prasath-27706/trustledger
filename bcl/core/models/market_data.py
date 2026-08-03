"""
BCL Core Domain Model — Market Data Models
Immutable universal tick data structures.
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Tick:
    """
    Universal Tick domain representation.
    Guarantees thread-safe, lock-free read access across processing threads.
    """
    symbol_id: str
    timestamp: datetime
    bid: float
    ask: float
    last: float
    volume: float
    sequence_id: int = 0


@dataclass(frozen=True)
class Bar:
    """
    Universal Bar (OHLCV) domain representation.
    """
    symbol_id: str
    timeframe: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
