# Indicator Engine Message Sequences

This document outlines the visual interaction message sequences and computation flows inside the modular Indicator Engine.

---

## 1. Indicator Initialization and Load Sequence
When a new indicator is loaded onto the chart workspace:

```mermaid
sequenceDiagram
    actor User
    participant UIController
    participant IndicatorManager
    participant IndicatorRegistry
    participant DependencyGraph
    participant IndicatorPlugin
    participant RenderManager

    User->>UIController: Select "Add Indicator" (e.g. MACD)
    UIController->>IndicatorManager: addIndicator(type, inputs)
    IndicatorManager->>IndicatorRegistry: create(type)
    IndicatorRegistry-->>IndicatorManager: indicatorInstance
    IndicatorManager->>DependencyGraph: addNode(indicatorInstance)
    DependencyGraph->>DependencyGraph: resolveTopologicalSort()
    
    IndicatorManager->>IndicatorPlugin: initialize(bars)
    IndicatorPlugin->>IndicatorPlugin: calculate(bars) (Full calculation)
    IndicatorPlugin-->>IndicatorManager: outputsSeries
    
    IndicatorManager->>RenderManager: registerIndicatorLayer(indicatorInstance)
    RenderManager->>RenderManager: trigger repaint
```

---

## 2. Live Tick Processing Sequence
When a live tick or new quote arrives on the terminal:

```mermaid
sequenceDiagram
    participant WebSockets
    participant ChartEngine
    participant IndicatorManager
    participant DependencyGraph
    participant IndicatorPlugin
    participant RenderManager

    WebSockets->>ChartEngine: addTick(price, volume)
    ChartEngine->>IndicatorManager: onTickUpdate(barIndex, bars)
    IndicatorManager->>DependencyGraph: getExecutionOrder()
    DependencyGraph-->>IndicatorManager: sortedIndicators
    
    loop For Each Indicator in execution order
        IndicatorManager->>IndicatorPlugin: update(barIndex, bars)
        IndicatorPlugin->>IndicatorPlugin: calculateIncremental(barIndex, bars)
        IndicatorPlugin-->>IndicatorManager: updateLatestOutputSeries()
    end
    
    IndicatorManager-->>ChartEngine: updatesComplete
    ChartEngine->>RenderManager: invalidateLayers()
    RenderManager->>RenderManager: draw() (paints indicators line overlays & subpanes)
```

---

## 3. Multi-Timeframe Recalculation Sequence
When calculations depend on higher timeframes (e.g., 5m indicator on 1m chart):

```mermaid
sequenceDiagram
    participant IndicatorManager
    participant TimeframeAggregator
    participant IndicatorPlugin
    participant SeriesOutputCache

    IndicatorManager->>TimeframeAggregator: aggregate(bars1m, "5m")
    TimeframeAggregator-->>IndicatorManager: bars5m
    
    IndicatorManager->>IndicatorPlugin: calculate(bars5m)
    IndicatorPlugin-->>IndicatorManager: outputs5m
    
    IndicatorManager->>TimeframeAggregator: mapToChartCoordinates(outputs5m, "5m", "1m")
    TimeframeAggregator-->>IndicatorManager: mappedOutputs1m
    
    IndicatorManager->>SeriesOutputCache: cache(mappedOutputs1m)
```
