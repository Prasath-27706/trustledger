import random
from datetime import datetime, timezone
from typing import List, Callable, Any
from .providers import BaseMarketProvider, ProviderCapabilities
from .market_models import Candle, Tick, Quote, OrderBookLevel, OrderBookSnapshot

class MockMarketProvider(BaseMarketProvider):
    """
    Mock provider implementation to simulate live and historical feed scenarios
    for automated testing.
    """
    name = "mock"

    def __init__(self) -> None:
        caps = ProviderCapabilities(
            has_historical_ohlc=True,
            has_realtime_ticks=True,
            has_level2_book=True
        )
        super().__init__(caps)
        self._tick_callback: Optional[Callable[[Tick], None]] = None
        self._book_callback: Optional[Callable[[OrderBookSnapshot], None]] = None

    def fetch_historical_ohlc(self, instrument: Any, start: datetime, end: datetime, timeframe: str) -> List[Candle]:
        candles = []
        base_price = 1.0850
        for i in range(10):
            ts = start
            candles.append(Candle(
                timestamp=ts,
                open=base_price,
                high=base_price + 0.0010,
                low=base_price - 0.0010,
                close=base_price + 0.0002,
                volume=100.0 + i * 10,
                tick_count=50
            ))
            base_price += 0.0002
        return candles

    def subscribe_live_ticks(self, instrument: Any, callback: Callable[[Tick], None]) -> None:
        self._tick_callback = callback

    def subscribe_live_book(self, instrument: Any, callback: Callable[[OrderBookSnapshot], None]) -> None:
        self._book_callback = callback

    def simulate_tick(self, instrument_symbol: str, price: float) -> None:
        """Helper to push mock tick events to active callbacks."""
        if self._tick_callback:
            tick = Tick(
                timestamp=datetime.now(timezone.utc),
                instrument=instrument_symbol,
                price=price,
                volume=1.5,
                source=self.name
            )
            self._tick_callback(tick)

    def simulate_book_snapshot(self, instrument_symbol: str, mid_price: float) -> None:
        """Helper to push mock Level 2 DOM snapshots to active callbacks."""
        if self._book_callback:
            bids = [OrderBookLevel(price=mid_price - i*0.0001, size=10.0 + i) for i in range(5)]
            asks = [OrderBookLevel(price=mid_price + i*0.0001, size=10.0 + i) for i in range(5)]
            snapshot = OrderBookSnapshot(
                timestamp=datetime.now(timezone.utc),
                instrument=instrument_symbol,
                bids=bids,
                asks=asks,
                depth=5
            )
            self._book_callback(snapshot)
