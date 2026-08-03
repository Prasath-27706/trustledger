"""
BCL Core Interface — IBclFacade
Unified public facade entry point for the trading platform engine.
"""

from abc import ABC, abstractmethod
from typing import List, Optional
from bcl.core.models.configuration import ConnectorConfiguration
from bcl.core.models.account import AccountSummary
from bcl.core.models.symbol import Symbol
from bcl.core.models.market_data import Bar


class IBclFacade(ABC):
    """
    Abstract entry point interface for platform consumers.
    Exposes high-level orchestration methods.
    """

    @abstractmethod
    async def start(self) -> bool:
        """Start BCL Core subsystem."""
        ...

    @abstractmethod
    async def stop(self) -> bool:
        """Stop BCL Core subsystem."""
        ...

    @abstractmethod
    async def connect_broker(self, config: ConnectorConfiguration) -> bool:
        """Connect and authenticate a broker connector using configuration object."""
        ...

    @abstractmethod
    async def disconnect_broker(self) -> bool:
        """Disconnect active broker session."""
        ...

    @abstractmethod
    async def get_account(self) -> AccountSummary:
        """Fetch current account summary."""
        ...

    @abstractmethod
    async def get_symbols(self) -> List[Symbol]:
        """Fetch venue symbols."""
        ...

    @abstractmethod
    async def get_historical_bars(self, symbol_id: str = "EURUSD", timeframe: str = "1m", count: int = 1000) -> List[Bar]:
        """Fetch historical candlestick bars for symbol."""
        ...

    @abstractmethod
    async def subscribe_symbol(self, symbol_id: Optional[str] = None) -> bool:
        """Subscribe to real-time market data ticks for symbol or default configuration symbol."""
        ...
