"""
BCL Core Interface — IBrokerConnector
Universal contract for all broker/exchange connector drivers.
Refinement 1 Enforced: No callback registration methods are exposed on connectors.
Connectors publish events directly into the BCL Event Bus.
"""

from abc import ABC, abstractmethod
from typing import List, Optional
from bcl.core.models.configuration import ConnectorConfiguration
from bcl.core.models.connection import ConnectionStatus
from bcl.core.models.account import AccountSummary
from bcl.core.models.symbol import Symbol
from bcl.core.models.market_data import Bar


class IBrokerConnector(ABC):
    """
    Abstract contract for connector drivers.
    Methods are strictly generic and venue-agnostic.
    """

    @abstractmethod
    async def initialize(self, config: ConnectorConfiguration) -> bool:
        """Initialize driver with unified ConnectorConfiguration object."""
        ...

    @abstractmethod
    async def shutdown(self) -> bool:
        """Shutdown connector and free underlying transport resources."""
        ...

    @abstractmethod
    async def connect(self) -> bool:
        """Establish transport socket and complete authentication."""
        ...

    @abstractmethod
    async def disconnect(self) -> bool:
        """Gracefully disconnect session."""
        ...

    @abstractmethod
    def get_connection_status(self) -> ConnectionStatus:
        """Return active connection lifecycle state."""
        ...

    @abstractmethod
    def is_connected(self) -> bool:
        """Return True if session is fully authenticated and connected."""
        ...

    @abstractmethod
    async def get_account(self) -> AccountSummary:
        """Fetch current normalized account summary."""
        ...

    @abstractmethod
    async def get_symbols(self) -> List[Symbol]:
        """Fetch normalized symbols supported by venue."""
        ...

    @abstractmethod
    async def subscribe_symbol(self, symbol_id: str) -> bool:
        """Subscribe to real-time market data ticks for symbol."""
        ...

    @abstractmethod
    async def unsubscribe_symbol(self, symbol_id: str) -> bool:
        """Unsubscribe from market data ticks for symbol."""
        ...

    @abstractmethod
    async def get_historical_bars(self, symbol_id: str, timeframe: str = "1m", count: int = 1000) -> List[Bar]:
        """Fetch historical candlestick bars for symbol and timeframe."""
        ...

    @abstractmethod
    async def ping(self) -> float:
        """Return round-trip latency in milliseconds."""
        ...
