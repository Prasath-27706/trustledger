import os
from datetime import datetime, timezone, timedelta
import pytest
from core.event_bus import EventBus
from core.market_models import (
    Instrument, Candle, Tick, Quote, OrderBookLevel, OrderBookSnapshot,
    TickUpdateEvent, QuoteUpdateEvent, BookUpdateEvent
)
from core.providers import UnsupportedCapabilityError
from core.mock_provider import MockMarketProvider
from core.twelvedata_provider import TwelveDataMarketProvider
from core.market_data_engine import MarketDataEngine

@pytest.fixture
def event_bus():
    return EventBus()

@pytest.fixture
def engine(event_bus):
    return MarketDataEngine(event_bus)

@pytest.fixture
def mock_instrument():
    return Instrument(
        symbol="EURUSD",
        asset_class="forex",
        exchange="OANDA",
        timezone="UTC",
        tick_size=0.0001,
        price_precision=4,
        trading_sessions=["24H"],
        currency="USD"
    )

@pytest.fixture
def jpy_instrument():
    return Instrument(
        symbol="USDJPY",
        asset_class="forex",
        exchange="OANDA",
        timezone="UTC",
        tick_size=0.01,
        price_precision=2,
        trading_sessions=["24H"],
        currency="JPY"
    )


# 1. Validation & Normalization Pipeline Tests
def test_pipeline_validation(engine):
    # Valid candle
    c_valid = Candle(datetime.now(), 1.0850, 1.0860, 1.0840, 1.0852, 100, 10)
    assert engine.pipeline.validate_candle(c_valid) is True

    # Inconsistent candle extremes (high < close)
    c_invalid = Candle(datetime.now(), 1.0850, 1.0840, 1.0830, 1.0852, 100, 10)
    assert engine.pipeline.validate_candle(c_invalid) is False

    # Inconsistent candle extremes (low > open)
    c_invalid2 = Candle(datetime.now(), 1.0850, 1.0860, 1.0855, 1.0852, 100, 10)
    assert engine.pipeline.validate_candle(c_invalid2) is False

    # Negative values
    c_negative = Candle(datetime.now(), -1.0850, 1.0860, 1.0840, 1.0852, 100, 10)
    assert engine.pipeline.validate_candle(c_negative) is False

    # Inverted spread quote
    q_inverted = Quote(datetime.now(), "EURUSD", 1.0860, 1.0850, 10, 10)
    assert engine.pipeline.validate_quote(q_inverted) is False


# 2. Time Synchronization Tests
def test_time_synchronization(engine):
    # Naive timestamp
    dt_naive = datetime(2026, 7, 27, 21, 0, 0)
    dt_normalized = engine.pipeline.normalize_time(dt_naive)
    assert dt_normalized.tzinfo == timezone.utc

    # Already aware timestamp
    dt_aware = datetime(2026, 7, 27, 21, 0, 0, tzinfo=timezone.utc)
    assert engine.pipeline.normalize_time(dt_aware) == dt_aware


# 3. Connection Manager & Reconnect Behavior
def test_connection_management(engine):
    provider = MockMarketProvider()
    engine.providers.register_provider(provider)
    engine.providers.set_active_provider("mock")

    assert engine.connections.connection_state == "DISCONNECTED"
    assert provider.is_connected() is False

    engine.connections.connect_active()
    assert engine.connections.connection_state == "CONNECTED"
    assert provider.is_connected() is True

    # Test reconnect simulation
    engine.connections.handle_reconnect()
    assert engine.connections.connection_state == "CONNECTED"
    assert provider.is_connected() is True

    engine.connections.disconnect_active()
    assert engine.connections.connection_state == "DISCONNECTED"
    assert provider.is_connected() is False


# 4. Duplicate Quote Suppression Tests
def test_duplicate_quote_suppression(engine, event_bus):
    provider = MockMarketProvider()
    engine.providers.register_provider(provider)
    engine.providers.set_active_provider("mock")
    engine.connections.connect_active()

    published_quotes = []
    def on_quote(event):
        published_quotes.append(event.payload)

    event_bus.subscribe(QuoteUpdateEvent, on_quote)

    ts = datetime.now(timezone.utc)
    quote1 = Quote(ts, "EURUSD", 1.0850, 1.0851, 100, 100)
    quote2 = Quote(ts, "EURUSD", 1.0850, 1.0851, 100, 100) # exact duplicate
    quote3 = Quote(ts + timedelta(seconds=1), "EURUSD", 1.0850, 1.0852, 100, 100) # new timestamp/price

    engine.handle_incoming_quote(quote1)
    engine.handle_incoming_quote(quote2)
    engine.handle_incoming_quote(quote3)

    # Output list should only hold quote1 and quote3; quote2 should be suppressed
    assert len(published_quotes) == 2
    assert published_quotes[0] == quote1
    assert published_quotes[1] == quote3


# 5. Multiple Subscriptions & Active Management
def test_subscription_management(engine, mock_instrument, jpy_instrument):
    engine.subscriptions.subscribe(mock_instrument, "1m")
    engine.subscriptions.subscribe(mock_instrument, "5m")
    engine.subscriptions.subscribe(jpy_instrument, "1H")

    subs = engine.subscriptions.get_subscriptions()
    assert "EURUSD" in subs
    assert "USDJPY" in subs
    assert "1m" in subs["EURUSD"]
    assert "5m" in subs["EURUSD"]
    assert "1H" in subs["USDJPY"]

    # Unsubscribe timeframe
    engine.subscriptions.unsubscribe(mock_instrument, "1m")
    assert "1m" not in subs["EURUSD"]
    assert "5m" in subs["EURUSD"]

    # Unsubscribe all timeframes clears the symbol
    engine.subscriptions.unsubscribe(mock_instrument, "5m")
    assert "EURUSD" not in subs


# 6. Provider Switching
def test_provider_switching(engine, mock_instrument):
    prov1 = MockMarketProvider()
    prov2 = TwelveDataMarketProvider(api_key="mock")

    engine.providers.register_provider(prov1)
    engine.providers.register_provider(prov2)

    engine.providers.set_active_provider("mock")
    assert engine.providers.get_active_provider() == prov1

    engine.providers.set_active_provider("twelvedata")
    assert engine.providers.get_active_provider() == prov2


# 7. Historical and Live Cache Operations
def test_cache_management(engine):
    # Live Cache reads/writes
    ts = datetime.now(timezone.utc)
    quote = Quote(ts, "EURUSD", 1.0850, 1.0851, 100, 100)
    engine.cache.live.update_quote(quote)
    assert engine.cache.live.get_quote("EURUSD") == quote

    # OrderBook snapshots
    snapshot = OrderBookSnapshot(ts, "EURUSD", [], [], 0)
    engine.cache.live.update_book(snapshot)
    assert engine.cache.live.get_book("EURUSD") == snapshot

    # Historical Cache read/write
    candles = [Candle(ts, 1.0850, 1.0860, 1.0840, 1.0852, 100, 10)]
    engine.cache.historical.add_candles("EURUSD", "15m", candles)
    assert engine.cache.historical.get_candles("EURUSD", "15m") == candles


# 8. Mock Provider Live Generation & Event Bus Pipeline
def test_mock_provider_live_events(engine, event_bus):
    provider = MockMarketProvider()
    engine.providers.register_provider(provider)
    engine.providers.set_active_provider("mock")
    
    # Wire callbacks
    provider.subscribe_live_ticks("EURUSD", engine.handle_incoming_tick)
    provider.subscribe_live_book("EURUSD", engine.handle_incoming_book)

    received_ticks = []
    received_books = []

    event_bus.subscribe(TickUpdateEvent, lambda e: received_ticks.append(e.payload))
    event_bus.subscribe(BookUpdateEvent, lambda e: received_books.append(e.payload))

    # Push simulated events from provider
    provider.simulate_tick("EURUSD", 1.0852)
    provider.simulate_book_snapshot("EURUSD", 1.0852)

    assert len(received_ticks) == 1
    assert received_ticks[0].price == 1.0852
    assert received_ticks[0].instrument == "EURUSD"

    assert len(received_books) == 1
    assert received_books[0].instrument == "EURUSD"
    assert received_books[0].depth == 5
