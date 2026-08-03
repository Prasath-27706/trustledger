import pytest
import os
import asyncio
import struct
import lzma
from unittest.mock import patch, MagicMock
from sqlalchemy import select
from layer0_execution.idempotency import IdempotentOrderGateway, PendingOrder, Base

DB_URL = os.getenv("TEST_DATABASE_URL", "postgresql+asyncpg://trustledger:changeme@localhost:5432/trustledger")

import pytest_asyncio

@pytest_asyncio.fixture
async def gateway():
    # Initialize the gateway
    gw = IdempotentOrderGateway(DB_URL)
    
    # Run SQLAlchemy metadata create_all for test DB (allowed for local test/dev envs)
    async with gw.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        
    yield gw
    
    # Cleanup table after tests
    async with gw.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await gw.engine.dispose()

@pytest.mark.asyncio
async def test_order_write_before_network_call(gateway):
    """
    SRS refs: NFR-1, NFR-2
    Asserts that the order is written to PostgreSQL with "pending" status 
    BEFORE the network call is executed.
    """
    called = False
    
    async def mock_send_fn(key, account_id, instrument, side, size):
        nonlocal called
        called = True
        # Query the database from inside the send_fn to ensure it was written BEFORE the call
        async with gateway.session_factory() as session:
            db_order = await session.get(PendingOrder, key)
            assert db_order is not None
            assert db_order.status == "pending"
            assert db_order.account_id == account_id
            assert db_order.instrument == instrument
            assert db_order.side == side
            assert db_order.size == size
        return True

    order = await gateway.submit(
        account_id="acc_123",
        instrument="EURUSD",
        side="buy",
        size=1.0,
        send_fn=mock_send_fn
    )
    
    assert called is True
    assert order.status == "confirmed"
    
    # Check that status is updated to confirmed in DB
    async with gateway.session_factory() as session:
        db_order = await session.get(PendingOrder, order.idempotency_key)
        assert db_order.status == "confirmed"

@pytest.mark.asyncio
async def test_order_failed_status_on_exception(gateway):
    """
    SRS refs: NFR-1
    Asserts that if the send_fn raises an exception, the status is updated to "failed".
    """
    async def mock_send_fn_fail(key, account_id, instrument, side, size):
        raise RuntimeError("API timeout")

    with pytest.raises(RuntimeError):
        await gateway.submit(
            account_id="acc_123",
            instrument="EURUSD",
            side="sell",
            size=2.5,
            send_fn=mock_send_fn_fail
        )

    # Re-query the database to verify it is marked as failed
    async with gateway.session_factory() as session:
        # Since we raised an exception, we need to query by account_id and side to find it
        stmt = select(PendingOrder).where(
            PendingOrder.account_id == "acc_123",
            PendingOrder.side == "sell",
            PendingOrder.size == 2.5
        )
        result = await session.execute(stmt)
        order = result.scalar_one()
        assert order.status == "failed"

@pytest.mark.asyncio
async def test_gateway_reconciliation(gateway):
    """
    SRS refs: NFR-2
    Asserts that reconcile query matches only the mismatching orders.
    """
    # Create two confirmed orders and one failed order
    async def mock_send_fn(key, account_id, instrument, side, size):
        return True

    o1 = await gateway.submit("acc_rec", "EURUSD", "buy", 1.0, mock_send_fn)
    o2 = await gateway.submit("acc_rec", "EURUSD", "buy", 2.0, mock_send_fn)
    
    async def mock_send_fn_fail(key, account_id, instrument, side, size):
        return False
    
    o3 = await gateway.submit("acc_rec", "EURUSD", "buy", 3.0, mock_send_fn_fail)

    # Broker only reports o1's idempotency key
    mismatches = await gateway.reconcile("acc_rec", [o1.idempotency_key])
    
    # o2 should be in mismatches because it was confirmed locally but missing on broker
    # o3 should NOT be in mismatches because status is failed
    assert len(mismatches) == 1
    assert mismatches[0].idempotency_key == o2.idempotency_key
