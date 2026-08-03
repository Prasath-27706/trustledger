from dataclasses import dataclass
from datetime import datetime
from typing import List, Callable, Any

class UnsupportedCapabilityError(Exception):
    """Raised when a market data provider is queried for an unsupported feature."""
    pass

@dataclass
class ProviderCapabilities:
    """Reusable encapsulation of capability flags supported by a provider."""
    has_historical_ohlc: bool = False
    has_realtime_bars: bool = False
    has_historical_ticks: bool = False
    has_realtime_ticks: bool = False
    has_level1_quotes: bool = False
    has_level2_book: bool = False
    has_time_and_sales: bool = False
    has_replay: bool = False

class BaseMarketProvider:
    """Standardized base class for all market data feed providers."""
    name: str = "base"

    def __init__(self, capabilities: ProviderCapabilities) -> None:
        self.capabilities = capabilities
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def fetch_historical_ohlc(self, instrument: Any, start: datetime, end: datetime, timeframe: str) -> List[Any]:
        if not self.capabilities.has_historical_ohlc:
            raise UnsupportedCapabilityError(f"Provider '{self.name}' does not support historical OHLC.")
        raise NotImplementedError

    def fetch_historical_ticks(self, instrument: Any, start: datetime, end: datetime) -> List[Any]:
        if not self.capabilities.has_historical_ticks:
            raise UnsupportedCapabilityError(f"Provider '{self.name}' does not support historical ticks.")
        raise NotImplementedError

    def subscribe_live_ticks(self, instrument: Any, callback: Callable[[Any], None]) -> None:
        if not self.capabilities.has_realtime_ticks:
            raise UnsupportedCapabilityError(f"Provider '{self.name}' does not support realtime ticks.")
        raise NotImplementedError

    def subscribe_live_book(self, instrument: Any, callback: Callable[[Any], None]) -> None:
        if not self.capabilities.has_level2_book:
            raise UnsupportedCapabilityError(f"Provider '{self.name}' does not support Level 2 book updates.")
        raise NotImplementedError

    def unsubscribe_live_ticks(self, instrument: Any) -> None:
        pass

    def unsubscribe_live_book(self, instrument: Any) -> None:
        pass
