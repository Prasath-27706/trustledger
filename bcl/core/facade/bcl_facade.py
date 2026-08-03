"""
BCL Core Infrastructure — BclFacade
Unified public facade entry point for the Broker Connectivity Layer.
"""

import logging
from typing import List, Optional

from bcl.core.interfaces.ifacade import IBclFacade
from bcl.core.interfaces.ibroker_connector import IBrokerConnector
from bcl.core.models.configuration import ConnectorConfiguration
from bcl.core.models.account import AccountSummary
from bcl.core.models.symbol import Symbol
from bcl.core.models.market_data import Bar
from bcl.core.event_bus.event_bus import BclEventBus
from bcl.connectors.mt5.mt5_connector import Mt5Connector

logger = logging.getLogger("bcl.facade")


class BclFacade(IBclFacade):
    """
    Main entry point for platform consumers.
    Orchestrates connection lifecycle, event bus access, and broker interactions.
    """

    def __init__(self, event_bus: Optional[BclEventBus] = None):
        self._event_bus = event_bus or BclEventBus()
        self._active_connector: Optional[IBrokerConnector] = None
        self._is_started = False

    def get_event_bus(self) -> BclEventBus:
        """Expose the BCL central event bus."""
        return self._event_bus

    async def start(self) -> bool:
        """Start BCL Core subsystem."""
        self._is_started = True
        logger.info("Broker Connectivity Layer (BCL Core v2.0) started.")
        return True

    async def stop(self) -> bool:
        """Stop BCL Core subsystem and disconnect active broker."""
        if self._active_connector:
            await self._active_connector.disconnect()
            await self._active_connector.shutdown()
            self._active_connector = None

        self._is_started = False
        logger.info("Broker Connectivity Layer (BCL Core) stopped.")
        return True

    async def connect_broker(self, config: ConnectorConfiguration) -> bool:
        """
        Connect and authenticate a broker using a ConnectorConfiguration object.
        Initializes the driver, connects, hydrates account info, and subscribes default symbol.
        """
        if not self._is_started:
            await self.start()

        logger.info(f"Instantiating connector for broker: {config.broker_name}")

        # Connector selection (MT5 driver for Milestone 1)
        if config.broker_name.upper() in ["MT5", "METATRADER 5", "METATRADER5"]:
            connector = Mt5Connector(event_bus=self._event_bus)
        else:
            logger.warning(f"Unknown broker '{config.broker_name}'. Defaulting to MT5 Connector driver.")
            connector = Mt5Connector(event_bus=self._event_bus)

        await connector.initialize(config)
        success = await connector.connect()

        if success:
            self._active_connector = connector
            logger.info(f"Successfully connected broker '{config.broker_name}' via BclFacade.")

            # Auto-subscribe to default symbol from ConnectorConfiguration
            if config.default_symbol:
                await self.subscribe_symbol(config.default_symbol)

            return True

        logger.error(f"Failed to connect broker '{config.broker_name}'.")
        return False

    async def disconnect_broker(self) -> bool:
        """Disconnect active broker session."""
        if self._active_connector:
            result = await self._active_connector.disconnect()
            self._active_connector = None
            return result
        return True

    async def get_account(self) -> AccountSummary:
        """Fetch current account summary from active connector."""
        if not self._active_connector:
            raise RuntimeError("No active broker connector available in BCL Facade.")
        return await self._active_connector.get_account()

    async def get_symbols(self) -> List[Symbol]:
        """Fetch symbol metadata list from active connector."""
        if not self._active_connector:
            raise RuntimeError("No active broker connector available in BCL Facade.")
        return await self._active_connector.get_symbols()

    async def get_historical_bars(self, symbol_id: str = "EURUSD", timeframe: str = "1m", count: int = 1000) -> List[Bar]:
        """Fetch historical candlestick bars from active connector."""
        if not self._active_connector:
            raise RuntimeError("No active broker connector available in BCL Facade.")
        return await self._active_connector.get_historical_bars(symbol_id=symbol_id, timeframe=timeframe, count=count)

    async def subscribe_symbol(self, symbol_id: Optional[str] = None) -> bool:
        """Subscribe to real-time ticks for a symbol."""
        if not self._active_connector:
            raise RuntimeError("No active broker connector available in BCL Facade.")

        target_symbol = symbol_id
        if not target_symbol and self._active_connector._config:
            target_symbol = self._active_connector._config.default_symbol

        if not target_symbol:
            target_symbol = "EURUSD"

        return await self._active_connector.subscribe_symbol(target_symbol)
