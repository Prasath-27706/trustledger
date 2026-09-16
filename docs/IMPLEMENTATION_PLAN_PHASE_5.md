# Implementation Plan — Phase 5: Indicator Engine

This document defines the architecture, mathematical formulations, calculations scheduler, and execution pipelines for the plugin-based **Indicator Engine** of the trading platform.

---

## 1. High-Level Subsystem Architecture

The Indicator Engine executes as a backend-independent calculation pipeline on the frontend, feeding on incoming canonical market events and computing indicator series dynamically:

```
                            MarketDataEvent
                                   ↓
                         IndicatorManager
                                   ↓
                 +─────────────────┼─────────────────+
                 ↓                 ↓                 ↓
       Plugin Registry     Dependency Graph     Data Window Manager
                 ↓                 ↓                 ↓
      Timeframe Aggregator     Scheduler       Series Output Cache
```

### Core Architecture Components

1. **IndicatorManager**: Master coordinator holding active indicator instances. Listens to WebSocket ticks or historical loading signals and coordinates recalculations.
2. **Indicator Plugin Registry**: Key-value lookup string table instantiating specific indicator subclasses (e.g. `'sma'`, `'rsi'`).
3. **Dependency Graph & Scheduler**: Resolves calculations order. If Indicator B (e.g., Signal Line) depends on Indicator A (e.g., MACD), the scheduler ensures A calculates before B using topological sorting.
4. **Data Window Manager**: Manages sliding buffers of inputs (e.g. a rolling window of 14 Close prices) to optimize memory allocations and execution latency.
5. **Timeframe Aggregator**: Rebuilds higher-timeframe candles (e.g., calculating 5m or 15m candles from incoming 1m ticks) for multi-timeframe indicator calculations.

---

## 2. Common Indicator Interface

Every indicator plugin inherits from the base `BaseIndicator` interface:

```typescript
interface Indicator {
    id: string;
    type: string;
    inputs: Record<string, any>; // e.g. { period: 14, source: 'close' }
    outputs: Record<string, number[]>; // e.g. { 'value': [1.0850, 1.0852, ...] }
    style: IndicatorStyle;
    
    initialize(bars: Candle[]): void;
    
    // Core calculation hooks
    calculate(bars: Candle[]): void; // Full recalculation
    update(barIndex: number, bars: Candle[]): void; // Incremental tick update
    
    reset(): void;
    serialize(): object;
    deserialize(data: object): void;
    clone(): Indicator;
    dispose(): void;
}

interface IndicatorStyle {
    color: string;
    width: number;
    lineStyle: 'solid' | 'dashed' | 'dotted';
    pane: 'overlay' | 'subpane';
}
```

---

## 3. Initial Indicator Catalog & Math Formulations

The initial implementation focuses on six core indicators:

### 1. Simple Moving Average (SMA)
* **Equation**: 
  $$\text{SMA}_t = \frac{1}{N} \sum_{i=0}^{N-1} \text{Price}_{t-i}$$
* **Incremental**: 
  $$\text{SMA}_t = \text{SMA}_{t-1} + \frac{\text{Price}_t - \text{Price}_{t-N}}{N}$$

### 2. Exponential Moving Average (EMA)
* **Equation**: 
  $$\text{EMA}_t = \text{Price}_t \times \alpha + \text{EMA}_{t-1} \times (1 - \alpha)$$
  where multiplier $\alpha = \frac{2}{N + 1}$.

### 3. Volume
* **Formulation**: Standard volume bar levels mapped to subpanes.

### 4. Volume Weighted Average Price (VWAP)
* **Equation**:
  $$\text{VWAP}_t = \frac{\sum (\text{Typical Price}_i \times \text{Volume}_i)}{\sum \text{Volume}_i}$$
  where Typical Price = $\frac{\text{High} + \text{Low} + \text{Close}}{3}$. Resets on daily session open.

### 5. Relative Strength Index (RSI)
* **Equation**:
  $$\text{RSI}_t = 100 - \frac{100}{1 + \text{RS}_t}$$
  where $\text{RS}_t = \frac{\text{Smoothed Gain}_t}{\text{Smoothed Loss}_t}$. Uses Wilder's smoothing technique.

### 6. Moving Average Convergence Divergence (MACD)
* **Dependencies**: MACD line = $\text{EMA}_{12} - \text{EMA}_{26}$. Signal Line = $\text{EMA}_9(\text{MACD line})$. Histogram = $\text{MACD line} - \text{Signal Line}$.

---

## 4. Calculation Scheduler & Optimization
* **Incremental Cache**: Incoming ticks update only the *latest* active index of the output series instead of recalculating the entire historical dataset.
* **Topological Sort**: If indicators are chained (e.g. SMA of RSI), the graph resolver automatically structures execution in dependencies order.

---

## 5. Multi-Timeframe (MTF) Support
* Uses a bar-aggregation mechanism to merge timeframe bars. For example, if the chart is on a 1-minute interval and the indicator requires a 5-minute timeframe:
  1. Incoming 1m candles are aggregated into a virtual 5m candle array.
  2. The indicator calculates outputs based on the 5m virtual array.
  3. Calculated 5m outputs are mapped back to 1m coordinates using timestamp lookup tables.

---

## 6. Testing Strategy
Write python tests under `tests/test_indicator_engine.py` verifying:
1. Mathematical correctness of SMA, EMA, RSI, VWAP, MACD values.
2. Recalculation vs Incremental updates equality (ensuring the incremental formulas match full calculations exactly).
3. Dependency graph topological sort solver execution.
4. Timeframe candle aggregation math.

---

## 7. Verification Plan
Confirm:
1. Auto-scaling recalculations on incoming ticks.
2. Synchronized alignments on chart zoom/pan movements.
3. Perfect execution replay integrity.
