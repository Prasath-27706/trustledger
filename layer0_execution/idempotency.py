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
import datetime
import inspect
import logging
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy import Column, String, Float, DateTime, select

logger = logging.getLogger(__name__)

Base = declarative_base()


class PendingOrder(Base):
    """
    SQLAlchemy model representing a pending order.
    SRS refs: FR-13, NFR-1, NFR-2
    """
    __tablename__ = "pending_orders"

    idempotency_key = Column(String(255), primary_key=True)
    account_id = Column(String(255), nullable=False)
    instrument = Column(String(255), nullable=False)
    side = Column(String(50), nullable=False)  # "buy" | "sell"
    size = Column(Float, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))
    status = Column(String(50), default="pending")  # pending | confirmed | failed | reconciled


class IdempotentOrderGateway:
    """
    Wraps a broker-specific order-submission call with an idempotency key
    and a local pending-order ledger stored in PostgreSQL, so retries never double-submit.
    SRS refs: FR-13, NFR-1, NFR-2
    """

    def __init__(self, db_url: str):
        self.engine = create_async_engine(db_url, echo=False)
        self.session_factory = sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )

    def new_key(self) -> str:
        return str(uuid.uuid4())

    async def submit(self, account_id: str, instrument: str, side: str, size: float, send_fn) -> PendingOrder:
        """
        Submits an order. The pending record is written to PostgreSQL BEFORE
        any network call is made (send_fn).
        """
        key = self.new_key()
        order = PendingOrder(
            idempotency_key=key,
            account_id=account_id,
            instrument=instrument,
            side=side,
            size=size,
            status="pending"
        )

        # 1. Write the pending status BEFORE the network call
        async with self.session_factory() as session:
            async with session.begin():
                session.add(order)
            # Commit happens automatically at the end of the begin block

        # 2. Perform the network call
        try:
            if inspect.iscoroutinefunction(send_fn):
                ok = await send_fn(key, account_id, instrument, side, size)
            else:
                ok = send_fn(key, account_id, instrument, side, size)
            
            status = "confirmed" if ok else "failed"
            order.status = status
        except Exception:
            order.status = "failed"
            # Update database status to failed upon exception
            async with self.session_factory() as session:
                async with session.begin():
                    db_order = await session.get(PendingOrder, key)
                    if db_order:
                        db_order.status = "failed"
            raise

        # 3. Update database status to confirmed/failed upon return
        async with self.session_factory() as session:
            async with session.begin():
                db_order = await session.get(PendingOrder, key)
                if db_order:
                    db_order.status = status
        
        return order

    async def reconcile(self, account_id: str, broker_reported_orders: list[str]) -> list[PendingOrder]:
        """
        Compare local pending records from PostgreSQL against what the broker
        actually reports on reconnect. Returns mismatches.
        FR reference: SRS NFR-2
        """
        async with self.session_factory() as session:
            stmt = select(PendingOrder).where(
                PendingOrder.account_id == account_id,
                PendingOrder.status == "confirmed"
            )
            result = await session.execute(stmt)
            confirmed_orders = result.scalars().all()

        mismatches = []
        for order in confirmed_orders:
            if order.idempotency_key not in broker_reported_orders:
                mismatches.append(order)
        return mismatches
