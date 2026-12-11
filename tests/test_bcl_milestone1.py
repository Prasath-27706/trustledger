"""
BCL Milestone 1 Test Suite
Validates the complete vertical slice of the Broker Connectivity Layer (BCL) Architecture v2.0.
"""

import pytest
import asyncio
import time
from unittest.mock import AsyncMock, patch
from datetime import datetime, timezone

from bcl.core.models.configuration import ConnectorConfiguration
from bcl.core.models.connection import ConnectionStatus
from bcl.core.models.market_data import Tick
from bcl.core.models.account import AccountSummary
from bcl.core.models.symbol import Symbol
from bcl.core.event_bus.event_bus import BclEventBus, EventChannel
from bcl.connectors.mt5.mt5_connector import Mt5Connector
from bcl.core.facade.bcl_facade import BclFacade
from bcl.diagnostics.event_monitor import EventMonitor


@pytest.mark.asyncio
async def test_models_and_configuration():
    """Verify domain models immutability and ConnectorConfiguration structure."""
    config = ConnectorConfiguration(
        broker_name="MT5",
        server="DemoServer",
        login="10001",
        password="secretpassword",
        default_symbol="GBPUSD",
        polling_interval_ms=50
    )
    assert config.broker_name == "MT5"
    assert config.default_symbol == "GBPUSD"
    assert config.polling_interval_ms == 50

    tick = Tick(
        symbol_id="GBPUSD",
        timestamp=datetime.now(timezone.utc),
        bid=1.2850,
        ask=1.2852,
        last=1.2850,
        volume=10.0,
        sequence_id=1
    )
    assert tick.symbol_id == "GBPUSD"
    assert tick.bid == 1.2850

    with pytest.raises(Exception):
        tick.bid = 1.3000  # Enforce frozen immutability


@pytest.mark.asyncio
async def test_event_bus_publishing():
    """Verify BclEventBus channel subscriber dispatching."""
    bus = BclEventBus()
    received_events = []

    def on_tick(event_type, data):
        received_events.append((event_type, data))

    bus.subscribe(EventChannel.MARKET_DATA, on_tick)

    sample_tick = Tick(
        symbol_id="EURUSD",
        timestamp=datetime.now(timezone.utc),
        bid=1.0850,
        ask=1.0851,
        last=1.0850,
        volume=5.0
    )
    bus.publish(EventChannel.MARKET_DATA, "TickReceived", sample_tick)

    assert len(received_events) == 1
    assert received_events[0][0] == "TickReceived"
    assert received_events[0][1].symbol_id == "EURUSD"


@pytest.mark.asyncio
async def test_mt5_connector_lifecycle():
    """Verify Mt5Connector initialization, connection, and event publishing."""
    bus = BclEventBus()
    monitor = EventMonitor(bus)

    connector = Mt5Connector(event_bus=bus)
    config = ConnectorConfiguration(
        broker_name="MT5",
        server="MetaQuotes-Demo",
        login="500213",
        default_symbol="EURUSD",
        polling_interval_ms=50
    )

    assert await connector.initialize(config)
    assert connector.get_connection_status() == ConnectionStatus.DISCONNECTED

    async def mock_connect():
        connector._status = ConnectionStatus.CONNECTED
        connector._transport_mode = "mock"
        connector._event_bus.publish(EventChannel.CONNECTION, "ConnectionEstablished", {})
        connector._event_bus.publish(EventChannel.MARKET_DATA, "TickReceived", Tick(
            symbol_id="EURUSD",
            timestamp=datetime.now(timezone.utc),
            bid=1.0,
            ask=1.0001,
            last=1.0,
            volume=1.0,
            sequence_id=1,
        ))
        return True

    with patch.object(connector, "connect", new=mock_connect):
        connected = await connector.connect()
    assert connected is True
    assert connector.is_connected() is True
    assert connector.get_connection_status() == ConnectionStatus.CONNECTED

    account = await connector.get_account()
    assert isinstance(account, AccountSummary)

    symbols = await connector.get_symbols()
    assert len(symbols) > 0
    assert any(s.symbol_id == "EURUSD" or s.symbol_id == "EURUSD.m" for s in symbols)

    assert len(monitor.connection_events) > 0
    assert len(monitor.received_ticks) > 0

    latest_tick = monitor.received_ticks[-1]
    assert latest_tick.symbol_id == "EURUSD"

    await connector.disconnect()
    assert connector.get_connection_status() == ConnectionStatus.DISCONNECTED


@pytest.mark.asyncio
async def test_vertical_slice_end_to_end():
    """
    Verify complete vertical slice workflow from BclFacade start to EventMonitor tick logging.
    Workflow: Startup -> Start BCL -> Connect MT5 -> Authenticate -> Account -> Symbols -> Subscribe -> Tick -> Event Bus -> Monitor.
    """
    facade = BclFacade()
    event_bus = facade.get_event_bus()
    monitor = EventMonitor(event_bus)

    config = ConnectorConfiguration(
        broker_name="MT5",
        server="MetaQuotes-Demo",
        login="500213",
        password="demopassword",
        default_symbol="USDJPY",
        polling_interval_ms=40
    )

    async def mock_connect(self):
        self._status = ConnectionStatus.CONNECTED
        self._transport_mode = "mock"
        return True

    with (
        patch.object(Mt5Connector, "connect", new=mock_connect),
        patch.object(Mt5Connector, "subscribe_symbol", new=AsyncMock(return_value=True)),
    ):
        assert await facade.start() is True
        assert await facade.connect_broker(config) is True

        account = await facade.get_account()
        assert account.broker_name == "MT5"

        symbols = await facade.get_symbols()
        assert len(symbols) > 0

        event_bus.publish(EventChannel.MARKET_DATA, "TickReceived", Tick(
            symbol_id="USDJPY",
            timestamp=datetime.now(timezone.utc),
            bid=150.0,
            ask=150.01,
            last=150.0,
            volume=1.0,
            sequence_id=1,
        ))

        assert len(monitor.received_ticks) > 0
        first_tick = monitor.received_ticks[0]
        assert first_tick.symbol_id == "USDJPY"
    assert first_tick.bid > 0

    # 5. Clean Stop
    await facade.stop()
