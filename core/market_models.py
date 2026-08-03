from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Any
from .event_bus import Event

@dataclass
class Instrument:
    symbol: str
    asset_class: str
    exchange: str
    timezone: str
    tick_size: float
    price_precision: int
    trading_sessions: List[str]
    currency: str

@dataclass
class Candle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    tick_count: int
    is_simulated: bool = False

@dataclass
class Tick:
    timestamp: datetime
    instrument: str
    price: float
    volume: float
    source: str

@dataclass
class Quote:
    timestamp: datetime
    instrument: str
    bid: float
    ask: float
    bid_size: float
    ask_size: float

@dataclass
class OrderBookLevel:
    price: float
    size: float
    order_count: Optional[int] = None

@dataclass
class OrderBookSnapshot:
    timestamp: datetime
    instrument: str
    bids: List[OrderBookLevel]
    asks: List[OrderBookLevel]
    depth: int
    is_simulated: bool = False

@dataclass
class Trade:
    timestamp: datetime
    price: float
    size: float
    side: str  # 'BUY' | 'SELL' | 'UNKNOWN'

@dataclass
class FootprintCell:
    price: float
    bid_volume: float
    ask_volume: float
    total_volume: float
    delta: float
    is_poc: bool = False

@dataclass
class VolumeProfile:
    symbol: str
    price_levels: Dict[float, float]
    poc_price: float
    value_area_high: float
    value_area_low: float

@dataclass
class DOM:
    symbol: str
    bids: List[OrderBookLevel]
    asks: List[OrderBookLevel]
    last_price: float
    spread: float

@dataclass
class ReplayEvent:
    event_id: str
    timestamp: datetime
    payload_type: str  # 'TICK' | 'QUOTE' | 'ORDERBOOK'
    payload: Any

# Event wrapper subclasses for event bus publishing
class CandleNewEvent(Event):
    pass

class CandleUpdateEvent(Event):
    pass

class TickUpdateEvent(Event):
    pass

class QuoteUpdateEvent(Event):
    pass

class BookUpdateEvent(Event):
    pass

class TradeUpdateEvent(Event):
    pass
