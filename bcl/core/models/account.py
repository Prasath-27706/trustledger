"""
BCL Core Domain Model — AccountSummary
Immutable universal account summary data structure.
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class AccountSummary:
    """
    Normalized account snapshot representation across venues.
    """
    account_id: str
    broker_name: str
    currency: str
    balance: float
    equity: float
    margin_used: float
    free_margin: float
    is_live: bool
    updated_at: datetime
