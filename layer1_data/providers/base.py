"""
Layer 1 — Provider-agnostic data source interface
SRS refs: FR-1, NFR-6 (extensibility)

Every data source (Dukascopy today, IBKR/Databento later) implements this
same interface. Nothing downstream (Layer 2 onward) should ever import a
provider-specific class directly — always code against MarketDataProvider.
"""
from abc import ABC, abstractmethod
from datetime import datetime
from ..schema import OrderBookSnapshot, Tick


class MarketDataProvider(ABC):
    """Abstract base for any market data source."""

    name: str = "base"

    @abstractmethod
    def get_historical(self, instrument: str, start: datetime, end: datetime) -> list[Tick]:
        """Return historical ticks for backtesting/validation (Layer 2)."""
        raise NotImplementedError

    @abstractmethod
    def stream_live(self, instrument: str):
        """
        Yield live Tick objects. Implementations should be async generators
        in the real implementation; kept sync here for stub simplicity.
        """
        raise NotImplementedError

    def get_depth(self, instrument: str) -> OrderBookSnapshot | None:
        """
        Optional: not all providers support order-book depth (e.g. Dukascopy
        historical is L1-only). Providers that don't support depth should
        return None rather than raise, so Layer 3/4 can degrade gracefully.
        """
        return None
