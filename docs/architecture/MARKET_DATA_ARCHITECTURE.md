# Permanent Market Data Architecture Specification

This document defines the permanent, provider-agnostic market data architecture for the trading platform. All future data integrations, storage implementations, and rendering systems must conform to this design.

---

## 1. High-Level Architecture

The platform partitions the data lifecycle into discrete, decoupled layers, ensuring that downstream rendering components never know which provider supplied the active feed.

```
Provider Feed (TwelveData, MT5, CSV, IBKR, etc.)
      ↓
Normalizer Layer (Map raw API responses to Canonical Models)
      ↓
Internal Market Model (Unified data structures)
      ↓
Storage Layer (Timeseries databases / pre-aggregated JSON/CSV)
      ↓
Event Bus (Pub/Sub message router)
      ↓
Chart Engine (Coordinate tracking & viewport virtualization)
      ↓
Renderers (Candlesticks, Footprints, DOM, Indicators, etc.)
```

### Layer Responsibilities

* **Provider Layer**: Interface wrapper around third-party endpoints, WebSockets, or local files. Its sole responsibility is network polling, WebSocket connectivity, error catching, and routing raw payloads.
* **Normalizer Layer**: Consumes raw provider JSON/CSV/binary structures and converts them into standardized *Canonical Models*. It handles symbol translations (e.g. `EURUSD` to `EUR/USD`).
* **Internal Market Model**: Holds the normalized models in memory, enforcing field types and precision metrics.
* **Storage Layer**: Persists tick/bar history for backtesting and fast retrieval. Employs partitioning and serialization protocols to cache pre-aggregated datasets.
* **Event Bus**: An in-memory, thread-safe message router. Allows decoupled modules (e.g. trading agents or renderers) to subscribe to real-time updates for specific instruments.
* **Chart Engine**: Tracks the active viewport coordinates (`pixelsPerBar`, `centerPrice`, etc.) and performs screen coordinate translations. It serves as the single source of truth for layout mapping.
* **Renderers**: Visual paint components that read purely from the viewport metrics and the canonical models. Renderers do not contain data retrieval or normalization logic.

---

## 2. Internal Market Models

Every provider must output data matching these canonical interfaces.

### 2.1 Candle
A standard bar containing summary volume and price-level data:
```typescript
interface Candle {
    timestamp: string;      // ISO 8601 Format (UTC)
    open: number;
    high: number;
    low: number;
    close: number;
    volume: number;         // Total traded volume (0 for quote-only markets)
    tickCount: number;      // Number of individual ticks in the bar
    isSimulated: boolean;
}
```

### 2.2 Tick
A raw transaction or quote update:
```typescript
interface Tick {
    timestamp: string;      // ISO 8601 millisecond resolution
    instrument: string;
    price: number;
    volume: number;
    source: string;         // Name of the source provider
}
```

### 2.3 Quote
Bid/Ask updates representing Level 1 market top-of-book:
```typescript
interface Quote {
    timestamp: string;
    instrument: string;
    bid: number;
    ask: number;
    bidSize: number;
    askSize: number;
}
```

### 2.4 OrderBookLevel
A single price tier inside the DOM (Depth of Market):
```typescript
interface OrderBookLevel {
    price: number;
    size: number;
    orderCount?: number;   // Populated only for Level 3 (Market-by-Order) feeds
}
```

### 2.5 OrderBookSnapshot
A snapshot of aggregated order books at a specific time:
```typescript
interface OrderBookSnapshot {
    timestamp: string;
    instrument: string;
    bids: OrderBookLevel[]; // Sorted descending by price
    asks: OrderBookLevel[]; // Sorted ascending by price
    depth: number;          // Number of levels available
    isSimulated: boolean;
}
```

### 2.6 Trade
A executed transaction from a Time & Sales feed:
```typescript
interface Trade {
    timestamp: string;
    price: number;
    size: number;
    side: 'BUY' | 'SELL' | 'UNKNOWN'; // Aggressor side determining footprint placement
}
```

### 2.7 FootprintCell
Bid and Ask volume accumulated at a single price level within a bar:
```typescript
interface FootprintCell {
    price: number;
    bidVolume: number;
    askVolume: number;
    totalVolume: number;
    delta: number;          // askVolume - bidVolume
    isPOC: boolean;         // Point of Control flag for the bar
}
```

### 2.8 VolumeProfile
Aggregated volume profile distribution across a range of prices:
```typescript
interface VolumeProfile {
    symbol: string;
    priceLevels: { [price: number]: number }; // Maps price to volume traded
    pocPrice: number;
    valueAreaHigh: number;
    valueAreaLow: number;
}
```

### 2.9 DOM
Current depth of market model consumed by the Order Book component:
```typescript
interface DOM {
    symbol: string;
    bids: OrderBookLevel[];
    asks: OrderBookLevel[];
    lastPrice: number;
    spread: number;
}
```

### 2.10 ReplayEvent
A wrapper to control playback states inside the simulation engine:
```typescript
interface ReplayEvent {
    eventId: string;
    timestamp: string;
    payloadType: 'TICK' | 'QUOTE' | 'ORDERBOOK';
    payload: Tick | Quote | OrderBookSnapshot;
}
```

---

## 3. Provider Abstraction

Providers are not expected to support every capability. The system polls provider capabilities and scales down features gracefully.

### Capability Flags Interface
```typescript
interface MarketProviderCapabilities {
    hasHistoricalOHLC: boolean;
    hasRealtimeBars: boolean;
    hasHistoricalTicks: boolean;
    hasRealtimeTicks: boolean;
    hasLevel1Quotes: boolean;
    hasLevel2Book: boolean;
    hasTimeAndSales: boolean;
    hasReplay: boolean;
}
```

### Handling Unsupported Capabilities
1. **Fallback/Mock Registration**: If a requested capability (e.g. `Level2Book`) returns `false`, the platform checks if a registered mock/simulator provider is activated.
2. **Graceful UI Degrade**: If no simulator is active, the UI overlay for that specific feature (e.g. the DOM panel) is disabled or grayed out, displaying: `"Not supported by active provider (TwelveData)"`.
3. **No Silent Fabrication**: Features like Footprints will **never** display flat fake values (e.g. 50/50 splits) unless the simulator is explicitly active and marked in the HUD.

---

## 4. Capability Matrix

| Provider | Candles | Ticks | DOM | Footprint | Volume Profile | Market Profile | Replay | Execution |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **TwelveData** | Real | No | No | No | No | Real (via OHLC) | No | No |
| **MT5** | Real | Real | Real | Real | Real | Real | No | Real |
| **Local Tick CSV** | Real | Real | No | Real | Real | Real | Real | No |
| **Replay Engine** | Simulated | Simulated | Simulated | Simulated | Simulated | Simulated | Real | Simulated |
| **Interactive Brokers**| Real | Real | Real | Real | Real | Real | No | Real |
| **dxFeed** | Real | Real | Real | Real | Real | Real | No | No |
| **CQG** | Real | Real | Real | Real | Real | Real | No | Real |
| **Rithmic** | Real | Real | Real | Real | Real | Real | No | Real |

---

## 5. Event Architecture

Decoupled communication is achieved via typed events over an in-memory event bus. Renderers subscribe to the event bus rather than direct provider instances.

### Event Types
* `CANDLE_NEW`: Triggered when a new bar opens.
* `CANDLE_UPDATE`: Triggered when the current active bar updates (last tick/close price changes).
* `TICK_UPDATE`: Broadcasts raw trade tick updates.
* `QUOTE_UPDATE`: Top-of-book bid/ask spreads change.
* `BOOK_UPDATE`: Depth of market (DOM) levels change.
* `TRADE_UPDATE`: Single time & sales print.
* `REPLAY_STEP`: Dispatched when the replay engine advances one step.
* `CONNECTION_STATUS`: Status of provider connection (Connected, Disconnected, Reconnecting).

---

## 6. Storage Strategy

```
Raw Ticks (CSV / Ingestion)
      ↓
Aggregator Script (Local Offline Pass)
      ↓
Combined Downsampled Schema (JSON Files containing OHLC + Traded Price Bins)
```

To support historical Footprint and Volume Profiles without overloading the browser's RAM, the storage engine employs pre-aggregated schemas:

* **Historical Bars (OHLCV)**: Cached locally in CSV format.
* **Historical Ticks**: Streamed and cached in binary format or high-performance Parquet format to optimize read speeds.
* **Footprint Aggregates**: Extracted offline by parsing raw tick data using the **Bid/Ask Rule** and saved directly as price bins inside JSON files.
* **DOM Snapshots**: Buffered in-memory and written only at specific high-frequency intervals.

---

## 7. Simulation Policy

Mocks must be strictly identified to prevent false confidence during trading:

1. **Explicit Visual Indicator**: Any component displaying simulated data must contain a yellow or orange status chip labeled `[SIMULATED]` in bold text.
2. **HUD Details**: Hovering over the simulation status displays the source: `[SIMULATED: Footprint built from close price due to lack of tick history in TwelveData]`.
3. **Audit Assertions**: Unit tests will check if `isSimulated` metadata is correctly flagged true for mock data objects.

---

## 8. Future Scalability

Adding a new provider is completely modular:

1. Create a class implementing the provider capability interface (e.g. `class RithmicProvider implements BaseProvider`).
2. Implement methods to fetch candles, ticks, and book snapshots.
3. Map the Rithmic native JSON payload to the *Canonical Models* (e.g., `RithmicOrderBook` -> `CanonicalOrderBookSnapshot`).
4. Register the provider in the `MarketDataOrchestrator` factory.
5. The `ChartEngine` and `Renderers` automatically receive the new feed without a single line of modifications!
