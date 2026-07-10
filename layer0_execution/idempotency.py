"""
Layer 0 — Execution Reliability
SRS refs: FR-13 (simulation mode uses this too), NFR-1 (idempotent), NFR-2 (availability)

Every order submitted to any broker/prop-firm API must carry an idempotency
key generated *before* the network call, with a local "pending" record
written before the call is made (so a crash mid-request can't lose track of
what was attempted). See capstone report Section 5 (Layer 0) and SRS
Section 2.3 step 7.
"""
import uuid
import time
from dataclasses import dataclass, field


@dataclass
class PendingOrder:
    idempotency_key: str
    account_id: str
    instrument: str
    side: str          # "buy" | "sell"
    size: float
    created_at: float = field(default_factory=time.time)
    status: str = "pending"   # pending | confirmed | failed | reconciled


class IdempotentOrderGateway:
    """
    Wraps a broker-specific order-submission call with an idempotency key
    and a local pending-order ledger, so retries never double-submit.

    TODO: replace the in-memory dict with a persistent table (Postgres) —
    this stub is intentionally minimal so the *pattern* is clear before
    wiring in real persistence.
    """

    def __init__(self):
        self._pending: dict[str, PendingOrder] = {}

    def new_key(self) -> str:
        return str(uuid.uuid4())

    def submit(self, account_id: str, instrument: str, side: str, size: float, send_fn) -> PendingOrder:
        """
        send_fn: callable(idempotency_key, account_id, instrument, side, size) -> bool
                 (the actual broker-specific network call, injected so this
                 class stays broker-agnostic)
        """
        key = self.new_key()
        order = PendingOrder(idempotency_key=key, account_id=account_id,
                              instrument=instrument, side=side, size=size)
        self._pending[key] = order  # write BEFORE the network call

        try:
            ok = send_fn(key, account_id, instrument, side, size)
            order.status = "confirmed" if ok else "failed"
        except Exception:
            order.status = "failed"
            raise
        return order

    def reconcile(self, account_id: str, broker_reported_orders: list[str]) -> list[PendingOrder]:
        """
        Compare local pending records against what the broker actually
        reports on reconnect. Returns mismatches for manual/automatic
        resolution rather than silently trusting either side.
        FR reference: SRS NFR-2 (loss of connectivity to one account must
        not block reconciliation for unaffected accounts).
        """
        mismatches = []
        for key, order in self._pending.items():
            if order.account_id != account_id:
                continue
            if order.status == "confirmed" and key not in broker_reported_orders:
                mismatches.append(order)
        return mismatches
