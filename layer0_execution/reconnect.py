"""
Layer 0 — Execution Reliability: reconnect / retry logic
SRS refs: NFR-1, NFR-2

Exponential backoff retry wrapper. Never blindly resends a request — always
checks the idempotency record (Layer 0's IdempotentOrderGateway) first, per
DECISIONS.md and SRS Section 2.3.
"""
import time
import random
from typing import Callable, TypeVar

T = TypeVar("T")


def retry_with_backoff(
    fn: Callable[[], T],
    max_attempts: int = 5,
    base_delay: float = 0.5,
    max_delay: float = 10.0,
) -> T:
    """
    Generic retry wrapper for any network call (broker API, data provider).
    Does NOT itself guarantee idempotency — callers submitting orders must
    go through IdempotentOrderGateway.submit(), not call this directly on
    a raw order-submission function.
    """
    attempt = 0
    while True:
        try:
            return fn()
        except Exception:
            attempt += 1
            if attempt >= max_attempts:
                raise
            delay = min(max_delay, base_delay * (2 ** (attempt - 1)))
            delay += random.uniform(0, delay * 0.1)  # jitter
            time.sleep(delay)


class ConnectionMonitor:
    """
    Tracks per-account connectivity state. Loss of connectivity to one
    account must never block reconciliation or execution for unaffected
    accounts (SRS NFR-2) — this class is what Layer 6 checks before
    including an account in a reservation round.
    """

    def __init__(self):
        self._status: dict[str, bool] = {}

    def mark_up(self, account_id: str) -> None:
        self._status[account_id] = True

    def mark_down(self, account_id: str) -> None:
        self._status[account_id] = False

    def is_up(self, account_id: str) -> bool:
        return self._status.get(account_id, False)

    def available_accounts(self, account_ids: list[str]) -> list[str]:
        return [a for a in account_ids if self.is_up(a)]
