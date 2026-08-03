from datetime import datetime, timezone
from typing import Dict, Any, List, Set, Callable, Optional
from .engine import BaseEngine
from .event_bus import EventBus
from .providers import BaseMarketProvider
from .market_models import (
    Instrument, Candle, Tick, Quote, OrderBookSnapshot,
    CandleNewEvent, CandleUpdateEvent, TickUpdateEvent, QuoteUpdateEvent, BookUpdateEvent
)

# 1. Provider Manager
class ProviderManager:
    def __init__(self) -> None:
        self._providers: Dict[str, BaseMarketProvider] = {}
        self._active_provider_name: Optional[str] = None

    def register_provider(self, provider: BaseMarketProvider) -> None:
        self._providers[provider.name] = provider

    def set_active_provider(self, name: str) -> None:
        if name not in self._providers:
            raise ValueError(f"Market provider '{name}' is not registered.")
        self._active_provider_name = name

    def get_active_provider(self) -> Optional[BaseMarketProvider]:
        if not self._active_provider_name:
            return None
        return self._providers.get(self._active_provider_name)


# 2. Subscription Manager
class SubscriptionManager:
    def __init__(self) -> None:
        self._subscriptions: Dict[str, Set[str]] = {}

    def subscribe(self, instrument: Instrument, timeframe: str = "1m") -> None:
        symbol = instrument.symbol
        if symbol not in self._subscriptions:
            self._subscriptions[symbol] = set()
        self._subscriptions[symbol].add(timeframe)

    def unsubscribe(self, instrument: Instrument, timeframe: str = "1m") -> None:
        symbol = instrument.symbol
        if symbol in self._subscriptions:
            self._subscriptions[symbol].discard(timeframe)
            if not self._subscriptions[symbol]:
                del self._subscriptions[symbol]

    def get_subscriptions(self) -> Dict[str, Set[str]]:
        return self._subscriptions


# 3. Connection Manager
class ConnectionManager:
    def __init__(self, provider_manager: ProviderManager) -> None:
        self.pm = provider_manager
        self.connection_state = "DISCONNECTED"

    def connect_active(self) -> None:
        provider = self.pm.get_active_provider()
        if provider:
            provider.connect()
            self.connection_state = "CONNECTED"

    def disconnect_active(self) -> None:
        provider = self.pm.get_active_provider()
        if provider:
            provider.disconnect()
            self.connection_state = "DISCONNECTED"

    def handle_reconnect(self) -> None:
        """Simulates connection loss and automatic recovery."""
        self.connection_state = "DISCONNECTED"
        provider = self.pm.get_active_provider()
        if provider:
            provider.disconnect()
            # Automatic reconnection attempt
            provider.connect()
            self.connection_state = "CONNECTED"


# 4. Cache Managers
class HistoricalCache:
    def __init__(self) -> None:
        self._cache: Dict[str, List[Candle]] = {}

    def add_candles(self, symbol: str, timeframe: str, candles: List[Candle]) -> None:
        key = f"{symbol}_{timeframe}"
        self._cache[key] = candles

    def get_candles(self, symbol: str, timeframe: str) -> List[Candle]:
        return self._cache.get(f"{symbol}_{timeframe}", [])


class LiveCache:
    def __init__(self) -> None:
        self._quotes: Dict[str, Quote] = {}
        self._snapshots: Dict[str, OrderBookSnapshot] = {}

    def update_quote(self, quote: Quote) -> bool:
        """
        Updates the cache with the latest quote.
        Filters and suppresses duplicate quotes (identical timestamps and price metrics).
        Returns True if cache updated, False if suppressed.
        """
        symbol = quote.instrument
        prev = self._quotes.get(symbol)
        if prev:
            # Check duplicate values
            if (prev.timestamp == quote.timestamp and
                prev.bid == quote.bid and
                prev.ask == quote.ask and
                prev.bid_size == quote.bid_size and
                prev.ask_size == quote.ask_size):
                return False  # Suppressed duplicate
        self._quotes[symbol] = quote
        return True

    def update_book(self, snapshot: OrderBookSnapshot) -> None:
        self._snapshots[snapshot.instrument] = snapshot

    def get_quote(self, symbol: str) -> Optional[Quote]:
        return self._quotes.get(symbol)

    def get_book(self, symbol: str) -> Optional[OrderBookSnapshot]:
        return self._snapshots.get(symbol)


class CacheManager:
    def __init__(self) -> None:
        self.historical = HistoricalCache()
        self.live = LiveCache()


# 5. Normalization & Validation Pipeline
class NormalizationPipeline:
    """
    Validates and normalizes market data values.
    Filters out malformed quotes (e.g. bid higher than ask, negative values)
    and synchronizes timestamps to UTC timezone.
    """
    def validate_candle(self, candle: Candle) -> bool:
        # Inconsistent candle extremes check
        if candle.high < candle.low or candle.high < candle.open or candle.high < candle.close:
            return False
        if candle.low > candle.open or candle.low > candle.close:
            return False
        if candle.open < 0 or candle.high < 0 or candle.low < 0 or candle.close < 0:
            return False
        return True

    def validate_tick(self, tick: Tick) -> bool:
        if tick.price <= 0 or tick.volume < 0:
            return False
        return True

    def validate_quote(self, quote: Quote) -> bool:
        if quote.bid <= 0 or quote.ask <= 0:
            return False
        if quote.bid > quote.ask:
            return False  # Reject inverted spreads
        return True

    def normalize_time(self, dt: datetime) -> datetime:
        """Normalizes time to aware UTC timezone."""
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)


# 6. Event Publisher
class EventPublisher:
    def __init__(self, event_bus: EventBus) -> None:
        self.bus = event_bus

    def publish_candle_new(self, candle: Candle) -> None:
        self.bus.publish(CandleNewEvent(payload=candle))

    def publish_candle_update(self, candle: Candle) -> None:
        self.bus.publish(CandleUpdateEvent(payload=candle))

    def publish_tick_update(self, tick: Tick) -> None:
        self.bus.publish(TickUpdateEvent(payload=tick))

    def publish_quote_update(self, quote: Quote) -> None:
        self.bus.publish(QuoteUpdateEvent(payload=quote))

    def publish_book_update(self, snapshot: OrderBookSnapshot) -> None:
        self.bus.publish(BookUpdateEvent(payload=snapshot))


# Core Engine Wrapper
class MarketDataEngine(BaseEngine):
    """
    Core Platform Engine managing active feeds, caching, and data pipelines.
    Registers with the EventBus to dispatch canonical market data updates.
    """
    def __init__(self, event_bus: EventBus) -> None:
        super().__init__("market_data")
        self.event_bus = event_bus
        
        self.providers = ProviderManager()
        self.subscriptions = SubscriptionManager()
        self.connections = ConnectionManager(self.providers)
        self.cache = CacheManager()
        self.pipeline = NormalizationPipeline()
        self.publisher = EventPublisher(self.event_bus)

    def fetch_historical(self, instrument: Instrument, start: datetime, end: datetime, timeframe: str = "1m") -> List[Candle]:
        provider = self.providers.get_active_provider()
        if not provider:
            raise RuntimeError("No active market provider is registered.")

        # Ensure start and end timestamps are normalized to UTC
        start_utc = self.pipeline.normalize_time(start)
        end_utc = self.pipeline.normalize_time(end)

        candles = provider.fetch_historical_ohlc(instrument, start_utc, end_utc, timeframe)
        
        # Validate and filter
        valid_candles = []
        for c in candles:
            c.timestamp = self.pipeline.normalize_time(c.timestamp)
            if self.pipeline.validate_candle(c):
                valid_candles.append(c)

        # Store in cache
        self.cache.historical.add_candles(instrument.symbol, timeframe, valid_candles)
        return valid_candles

    def handle_incoming_tick(self, tick: Tick) -> None:
        """Invoked when a live provider dispatches a raw tick update."""
        tick.timestamp = self.pipeline.normalize_time(tick.timestamp)
        if self.pipeline.validate_tick(tick):
            self.publisher.publish_tick_update(tick)

    def handle_incoming_quote(self, quote: Quote) -> None:
        """Invoked when a live provider dispatches a raw quote update."""
        quote.timestamp = self.pipeline.normalize_time(quote.timestamp)
        if self.pipeline.validate_quote(quote):
            # Check duplicate suppression
            if self.cache.live.update_quote(quote):
                self.publisher.publish_quote_update(quote)

    def handle_incoming_book(self, snapshot: OrderBookSnapshot) -> None:
        """Invoked when a live provider dispatches Level 2 DOM snapshots."""
        snapshot.timestamp = self.pipeline.normalize_time(snapshot.timestamp)
        self.cache.live.update_book(snapshot)
        self.publisher.publish_book_update(snapshot)
