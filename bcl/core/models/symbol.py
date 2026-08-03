"""
BCL Core Domain Model — Symbol
Universal symbol metadata data structure.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Symbol:
    """
    Normalized symbol metadata representation across venues.
    """
    symbol_id: str
    raw_symbol: str
    base_currency: str
    quote_currency: str
    tick_size: float
    description: str = ""
