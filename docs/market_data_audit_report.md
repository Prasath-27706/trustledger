# Market Data Integration Technical Audit Report

This report presents a thorough audit of the market data ingestion, storage, and rendering pipeline, focusing on TwelveData and local CSV data sources.

---

## Phase 1 — Pipeline Audit

```mermaid
graph TD
    A[Data Provider: TwelveData / Local CSV] -->|OHLCV REST / CSV Line| B[API Endpoint: /api/v1/history]
    B -->|FastAPI JSON Response| C[Frontend Client]
    C -->|OrderFlowChart.bars Array| D[Renderers]
    D --> E[Candlestick Renderer]
    D --> F[Footprint Renderer]
    D --> G[DOM Renderer]
    D --> H[Volume Profile Renderer]
```

### 1. Data Provider (TwelveDataProvider / CSV File)
* **What data is received**: 
  * TwelveData: OHLC values + historical daily/weekly volume (where available). Forex pairs do not have real traded volume; instead, they return tick count or `0` depending on the broker feeds.
  * Local CSV: Raw ticks (`Date;Bid;Ask;Last;Volume;Flags`) or pre-aggregated OHLCV values.
* **Preserved fields**: `timestamp`, `open`, `high`, `low`, `close`, `volume`.
* **Discarded fields**: Real-time tick details, bid/ask spreads, order size, and trade aggressor flags.
* **Assumptions**: TwelveData assumes that close price can act as a nominal bid price, and hardcodes `ask = bid + 0.0001`.
* **Correctness**: **Incorrect for advanced order flow.** Mapping bar-aggregated candles into tick schemas loses all micro-structure data needed for volume profiling and footprints.

### 2. API Endpoint (`/api/v1/history`)
* **What data is received**: Dataclass list of `Tick` models.
* **Preserved fields**: `timestamp`, `open`, `high`, `low`, `close`.
* **Discarded fields**: Custom tick counts.
* **Assumptions**: 
  * Mock volume is generated using: `int(100 + (t.timestamp.second * 10) % 500)`.
  * Dummy footprints are generated using a single-price bin at `close` price with hardcoded `bid_volume: 50` and `ask_volume: 50`.
* **Correctness**: **Completely simulated.** It returns fake order flow cells, which explains why cells always show 50|50 splits at the close price.

### 3. Chart Engine & Renderers
* **Internal Data Model**: Stores an array `this.bars` where each element represents a candle containing simulated `ticks` dictionaries.
* **Footprint Renderer**: Renders cells directly using the simulated `ticks` dictionary. Since only a single close price cell is present, the footprint looks like a single green or red bar at the close price.
* **DOM / Ladder Renderer**: Level 2 depth data is simulated in the frontend or backend because there is no API stream for the order book.
* **Volume Profile Renderer**: Sums the volume of the single-price bins. Since only the close price has volume, the profile looks like a spike at close price clusters.

---

## Phase 2 — Data Capability Matrix (TwelveData)

TwelveData is a retail broker/data aggregator primarily optimized for standard chart rendering. The matrix below outlines TwelveData's capabilities:

| Feature | Possible | Requires Simulation | Impossible | Reason |
| :--- | :---: | :---: | :---: | :--- |
| **Candlesticks** | **Yes** | No | No | Supported via historical time-series API. |
| **Volume** | **Yes** | No | No | Available, but Forex volume is tick volume rather than transaction volume. |
| **VWAP** | **Yes** | No | No | Can be computed directly from OHLCV. |
| **Footprint** | No | **Yes** | No | Historical tick trades with bid/ask buy/sell direction are not provided. |
| **Volume Profile** | No | **Yes** | No | Only close-price profiles are possible without price-level volume details. |
| **Market Profile** | **Yes** | No | No | Uses time-at-price and can be derived from standard OHLCV candles. |
| **DOM** | No | **Yes** | No | TwelveData does not provide historical or real-time Level II Forex depth. |
| **Order Flow Delta** | No | **Yes** | No | Requires real transaction records of buyers vs. sellers. |
| **Bid/Ask Imbalance** | No | **Yes** | No | Requires Level 1/2 real-time bid/ask size histories. |
| **Liquidity Heatmap** | No | No | **Yes** | Requires Level II depth history (unsupported). |

---

## Phase 3 — Current Implementation Review

### 1. Footprint Implementation
* **Status**: **Simulated (Built from OHLC Close)**.
* **Why it looks incorrect**: The backend lacks tick details and places a single dummy cell at the candle's close price with a hardcoded `50 | 50` split. The rest of the candle range contains no footprint cells.

### 2. Depth of Market (DOM)
* **Status**: **Simulated**.
* **Why it looks incorrect**: Generated from nominal spreads and mock random sizes around the current price rather than real broker books.

### 3. Volume Profile
* **Status**: **Simulated (Point of Control Spikes)**.
* **Why it looks incorrect**: Since the backend places 100% of the bar's volume at the close price level, the Volume Profile renders as a series of disjointed spikes at close prices instead of a smooth bell curve.

### 4. Liquidity Heatmap
* **Status**: **Simulated / Non-existent**.
* **Why it looks incorrect**: The database does not record order book depth history, rendering heatmaps impossible without pre-recorded Level 2 streams.

---

## Phase 4 — Architecture Review

The current ingestion design relies on direct provider instantiation inside the endpoints:

```python
provider = TwelveDataProvider(api_key=apikey)
```

This tightly couples the API endpoints to TwelveData, preventing clean integration of professional brokers (MT5, Interactive Brokers, Rithmic, CQG, dxFeed).

### Proposed Solution: Provider Abstraction Layer

We recommend introducing a unified **Market Data Orchestrator** and a common provider interface:

```python
class BaseDataProvider(ABC):
    @abstractmethod
    def fetch_historical_ohlc(self, symbol: str, timeframe: str, limit: int) -> List[Candle]:
        pass

    @abstractmethod
    def fetch_historical_ticks(self, symbol: str, start: datetime, end: datetime) -> List[TickUpdate]:
        pass

    @abstractmethod
    def subscribe_live_book(self, symbol: str) -> AsyncGenerator[OrderBookSnapshot, None]:
        pass
```

---

## Phase 5 — Recommendations

### 1. Root Cause Analysis
Professional charts require tick-level details. Retail APIs (TwelveData) only supply candle aggregates. To bypass this, the API mock-fills the missing data, leading to flat footprints, unrealistic DOM ladders, and spiked volume profiles.

### 2. Missing Data Fields
* **Tick Trades History**: To build real historical footprints and volume profiles.
* **L2 Depth Book Updates**: To populate realistic DOM lists and liquidity heatmaps.

### 3. Recommended Refactor & Roadmap
To display real footprint data using the **3.4 GB tick file** (`EURUSD_Ticks_FIXED.csv`), we should adjust our aggregator script to keep track of the **volume distribution by price level** (using the Bid/Ask rule):

1. **Step 1: Update Ticks CSV Aggregator**:
   Update our local offline parser to aggregate and store the volume traded at each price level (in bins) inside the downsampled files (e.g. storing footprint profiles directly in `EURUSD_1m_profile.json`).
2. **Step 2: Update Backend History REST API**:
   Serve this real aggregated profile data when requested instead of dummy `50 | 50` mocks.
3. **Step 3: Update DOM Simulator**:
   Switch the DOM to use MT5 Bridge Level 2 live quotes when connected.
