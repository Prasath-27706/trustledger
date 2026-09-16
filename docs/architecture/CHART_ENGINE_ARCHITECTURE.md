# Chart Engine Architecture Specification (Long-Term Visualization Framework)

This document defines the permanent architectural blueprint for the charting visualization engine. All future user interface modules, custom rendering layers, drawing components, and third-party plugins must conform strictly to these design patterns.

---

## 1. High-Level Architecture

The chart engine is structured as a decoupled unidirectional pipeline to isolate data updates from layout calculation and canvas drawing.

```
                  Market Data / Replay Updates
                              ↓
                         DataManager
                              ↓
                        Chart Engine
                              ↓
                        Viewport Model (Single Source of Truth)
                              ↓
                 Coordinate Transformation Engine
                              ↓
                        Render Manager
                              ↓
             Layer Renderers (Background, Candles, DOM, etc.)
                              ↓
                      Canvases (HTML5 Canvas)
```

### Module Responsibilities

* **DataManager**: Manages historical cache and real-time streams of canonical models. It serves as the local database abstraction.
* **Chart Engine**: The central coordinator orchestrating interaction callbacks, state machines, and layout updates.
* **Viewport Model**: Represents the camera properties (pan, scale, price bounds). It is the single source of truth for the chart's dimensional state.
* **Coordinate Transformation Engine**: Translates real-world values (time, price) into viewport relative pixels, and vice versa.
* **Render Manager**: Orchestrates the draw cycle, manages layered canvas invalidation, and processes frame budgets.
* **Layer Renderers**: Individual canvas painting modules. They do not maintain internal data-fetching or coordinate-calculation states.
* **Canvases**: HTML5 canvas layers stacked using CSS absolute positioning.

---

## 2. Viewport Engine

The `Viewport` class functions as the single source of truth for coordinate transformations and zoom calculations.

### Viewport Properties
```typescript
interface Viewport {
    centerBar: number;          // Center point on the X axis (index coordinate)
    centerPrice: number;        // Center point on the Y axis (absolute price value)
    pixelsPerBar: number;       // Horizontal spacing scale
    pixelsPerPrice: number;     // Vertical price scale
    visibleRange: {             // Left/Right boundaries
        startBar: number;
        endBar: number;
    };
    visiblePriceRange: {        // Bottom/Top boundaries
        minPrice: number;
        maxPrice: number;
    };
    futureMargin: number;       // Padding space on the right for blank charts (bars)
    autoScale: boolean;         // Adjust Y axis price bounds to fit visible candles
    manualScale: boolean;       // Enable free vertical panning/scaling
    lockedScale: boolean;       // Keep aspect ratio fixed (for footprints/orderflow)
    logarithmicScale: boolean;  // Logarithmic pricing scale
    chartWidth: number;         // Canvas width in pixels (excluding axes)
    chartHeight: number;        // Canvas height in pixels (excluding axes)
}
```

### Single Source of Truth Rationale
By encapsulating layout dimensions inside a single Viewport model:
* Synchronizing multiple charts is achieved by sharing the same Viewport state.
* Coordinate calculations are simplified because renderers access identical camera properties.
* Panning and zooming decouple from rendering logic; updates are processed by changing Viewport values and triggering a redraw.

---

## 3. Coordinate Transformation Engine

All position mappings must route through the coordinate transformation module. Custom coordinate calculations inside renderers are prohibited.

### Required Transform Functions

* **`barToX(barIndex: number) -> XPixel`**: Maps a floating bar index to the canvas X pixel.
* **`xToBar(x: XPixel) -> barIndex`**: Inverse map translating screen X coordinate to a bar index.
* **`priceToY(price: number) -> YPixel`**: Maps an absolute price value to canvas Y coordinate.
* **`yToPrice(y: YPixel) -> price`**: Inverse map translating screen Y coordinate to a price level.
* **`screenToChart(screenX: number, screenY: number) -> { bar: number, price: number }`**: Converts DOM screen coordinates to bar/price values.
* **`chartToScreen(bar: number, price: number) -> { x: number, y: number }`**: Converts bar/price coordinates back to screen pixels.
* **`timeToBar(time: EpochTime) -> barIndex`**: Searches the dataset for the nearest bar index corresponding to the given timestamp. Handles weekends/holidays naturally.
* **`barToTime(barIndex: number) -> EpochTime`**: Resolves the timestamp for a given bar index. Extrapolates out-of-bounds queries using average bar intervals.

---

## 4. Time Scale Engine

The time scale axis at the bottom dynamically groups timestamps to remain readable at any zoom level.

* **Adaptive Label Density**: The engine monitors screen spacing and dynamically swaps grid densities (e.g. swapping label intervals from `1 minute` → `5 minutes` → `1 hour` → `1 day`).
* **Major & Minor Ticks**: Distinguishes session open/close boundaries (major ticks) from intraday bars (minor ticks) using varying font weights and grid line alphas.
* **Trading Sessions, Weekends, & Holidays**: Skips trading gaps (non-trading hours) on the X axis to prevent chart distortion.
* **Future Margin**: Allows scrolling past the current price, showing blank workspace area on the right.
* **Replay Support**: Dynamically limits the maximum visible timeline index during playbacks.

---

## 5. Price Scale Engine

The price scale axis on the right side manages values translation and tags overlays.

* **Auto Scale**: Adjusts `centerPrice` and `pixelsPerPrice` in real-time to fit the high/low range of the visible candles.
* **Manual Scale**: Disables auto scaling when the user pans vertically. Double-clicking the price scale restores auto scaling.
* **Percentage & Log Scales**: Normalizes absolute price differences to percentage offsets or logarithmic increments.
* **Independent Scales**: Indicators (e.g. RSI, MACD) render on separate pane viewports with their own min/max limits.
* **Detached Scales**: Supports dragging and detaching the price scale into a floating panel.

---

## 6. Rendering Pipeline

To maintain modularity and high performance, the engine processes drawing layers sequentially:

```
  1. Background (Solid canvas background)
        ↓
  2. Grid (Horizontal/Vertical dashed lines)
        ↓
  3. Candles (Body, wicks, and volume histogram overlays)
        ↓
  4. Volume (Raw volume bars)
        ↓
  5. Indicators (Technical overlays: Moving Averages, Bollinger Bands, etc.)
        ↓
  6. Footprint (Numbers bars bid/ask profiles)
        ↓
  7. Volume Profile (VPVR session distribution bins)
        ↓
  8. Market Profile (Time-at-price histograms)
        ↓
  9. DOM Overlay (Depth ladders and order-flow corridors)
        ↓
 10. Orders (Live positions and pending limit tags)
        ↓
 11. Drawings (Trend lines, Fib levels, user annotations)
        ↓
 12. Replay Cursor (Historical marker overlays)
        ↓
 13. Crosshair (Snapping dotted crosshair lines)
        ↓
 14. Price Scale (Right scale rendering + current price tag)
        ↓
 15. Time Scale (Bottom timeline rendering + crosshair date tags)
        ↓
 16. HUD (Top-left information legends and details overlay)
```

---

## 7. Interaction Engine

The interaction module routes user input events into the `Viewport` or active plugins.

### Input State Machine
```
  [Idle] ── Hover ──> [Crosshair]
     │
     ├── Mouse Down ──> [Panning] (Drag on main chart)
     ├── Mouse Down ──> [Zoom] (Drag on price/time scales)
     ├── Selection ───> [Dragging] (Moving annotations or orders)
     └── Select Tool ──> [Drawing] (Drawing trend lines / Fib levels)
```

### Event Routing Model
1. The **Interaction Controller** captures mouse, touch, keyboard, and stylus inputs.
2. It queries the active state (e.g. `'Drawing'`).
3. If drawing, it redirects DOM coordinates to the active drawing plugin.
4. If in `'Panning'` state, it updates `centerBar` and `centerPrice` inside the Viewport model and triggers a redraw.

---

## 8. Drawing Engine

Drawings are implemented as isolated plugins following a common interface.

### Drawing Plugin Interface
```typescript
interface DrawingPlugin {
    draw(ctx: CanvasRenderingContext2D, transforms: CoordinateTransform): void;
    hitTest(x: number, y: number, transforms: CoordinateTransform): boolean;
    move(deltaBar: number, deltaPrice: number): void;
    resize(handleId: string, mouseBar: number, mousePrice: number): void;
    serialize(): string; // Store coordinates in barIndex/price (real-world values)
    deserialize(data: string): void;
    snap(mouseBar: number, mousePrice: number, engine: ChartEngine): { bar: number, price: number };
}
```

Supported types include: `Trend Line`, `Ray`, `Rectangle`, `Ellipse`, `Pitchfork`, `Fibonacci Retracement`, `Anchored VWAP`, and `Risk Reward tool`.

---

## 9. Indicator Engine

Indicators are treated as modular computation blocks.

### Indicator Interface
```typescript
interface IndicatorPlugin {
    id: string;
    name: string;
    settings: { [key: string]: any };
    initialize(): void;
    calculate(bars: Candle[]): any[]; // Compute values arrays
    draw(ctx: CanvasRenderingContext2D, transforms: CoordinateTransform, computedData: any[]): void;
    update(latestBar: Candle): void;
}
```

---

## 10. Crosshair Engine

The crosshair tracks mouse hover positions and provides visual alignment markers:
* **Snapping**: Snaps the vertical crosshair line to the nearest candle's center coordinates (`barToX(nearestIndex)`).
* **Labels**: Draws high-contrast labels centered exactly on the axis grids at the snapped crosshair positions.
* **Drawing/Replay Snapping**: Snaps cursor anchors to high/low/close values of candles if drawing tools are active.

---

## 11. Multi-Chart System

Supports multi-window layouts with synchronization rules:
* **Group IDs**: Charts are assigned to synchronization groups (e.g. Group "A").
* **Sync Properties**: Link parameters:
  * `symbol`: Changing symbol updates all group members.
  * `timeframe`: Aligns time scales.
  * `crosshair`: Renders hover crosshair lines across all open charts.
  * `drawings`: Shares drawing objects on identical instruments.

---

## 12. Layout Manager

The platform coordinates layout grids via an absolute layout system:
* **Docking Panels**: Supports snapping panels to the top, bottom, left, or right edges.
* **Floating Canvases**: Promotes canvas overlays into independent popup browser windows.
* **Workspace Templates**: Serializes layout states, active chart symbols, and themes to JSON for easy restoration.

---

## 13. Performance Architecture

To maintain smooth **60+ FPS** rendering across thousands of price candles, the engine uses:

1. **Viewport Virtualization**: Computes visible index boundaries using binary search on dataset timestamps, rendering only the visible candles plus a 100-bar buffer.
2. **Layer Invalidation (Dirty Rendering)**: Renders static components (Grid, Candle history) to background canvases. Volatile elements (Crosshair, Live indicators) paint on a separate transparent top-level canvas to avoid full-screen redraws.
3. **Object Pooling**: Pre-allocates drawing models and tick vectors, reducing garbage collector overhead.

---

## 14. Plugin Architecture

Third-party features (DOM widgets, AI assistants, backtesting trackers) register with the core engine hooks without altering core visualization code.

```typescript
interface ChartPlugin {
    id: string;
    onRegister(engine: ChartEngine): void;
    onUnregister(engine: ChartEngine): void;
    onPreRender(ctx: CanvasRenderingContext2D): void;
    onPostRender(ctx: CanvasRenderingContext2D): void;
}
```

---

## 15. Theme System

Supports deep customization of styles:
* **Color Schemes**: Harmonious palettes (HSL tailormade backgrounds, vibrant candle colors).
* **Typography**: Clean monospace fonts for scales and labels (e.g. JetBrains Mono, Inter).
* **Grid Styles**: Custom solid, dashed, or dotted lines.

---

## 16. Future Scalability

* **Footprints**: Rendered as a sub-layer inside the candle drawing sequence, drawing bid/ask numbers only when `pixelsPerBar` exceeds a minimum visibility threshold.
* **DOM Overlay**: Draws direct order ladders within the viewport margins using standard transforms.
* **Market Replay**: Simulates tick playback by hiding future bars from the Viewport boundaries.

---

## 17. Design Principles

All development must conform to these rules:
1. **Single Source of Truth**: The Viewport model controls all coordinate translations.
2. **Separation of Concerns**: Rendering logic contains no data fetching.
3. **No Duplicated Coordinate Calculations**: Coordinates are calculated only via the transformation engine.
4. **SOLID Principles**: Decoupled classes with interface bindings.

---

## 18. Implementation Roadmap

The refactoring of the custom engine into the permanent architecture is split into five progressive phases.

```
Phase 1: Core Viewport & Transforms
      ↓
Phase 2: Interaction State Machine
      ↓
Phase 3: Layered Rendering Pipeline
      ↓
Phase 4: Drawings & Indicator Plugins
      ↓
Phase 5: Performance & Virtualization
```

### Phase 1: Core Viewport & Transforms
* **Objective**: Establish `Viewport` class and coordinate transform methods.
* **Affected Modules**: `orderflow_chart.js`.
* **Regression Risks**: Initial rendering offsets or alignment issues.
* **Verification**: Verify that daily and intraday charts center correctly on startup.
* **Complexity**: Medium.

### Phase 2: Interaction State Machine
* **Objective**: Set up interaction state tracking for Panning, Zooming, and Drawing states.
* **Affected Modules**: Event handlers and mouse listeners in `orderflow_chart.js`.
* **Regression Risks**: Panning bugs or zoom anchor slipping.
* **Verification**: Verify mouse wheel zooms horizontal axis over main chart, and vertical scale over the price axis.
* **Complexity**: Medium.

### Phase 3: Layered Rendering Pipeline
* **Objective**: Refactor drawing operations into modular layer renderers.
* **Affected Modules**: All render functions inside `orderflow_chart.js`.
* **Regression Risks**: Overlapping drawing bugs.
* **Verification**: Verify layout sequence aligns correctly from background to crosshair.
* **Complexity**: Medium.

### Phase 4: Drawings & Indicator Plugins
* **Objective**: Convert annotations and technical overlays into real-world coordinate plugins.
* **Affected Modules**: Drawings manager and SMA rendering methods.
* **Regression Risks**: Existing drawing persistence or rendering offsets.
* **Verification**: Verify that trend lines and SMA indicators move in perfect sync during panning and zooming.
* **Complexity**: High.

### Phase 5: Performance & Virtualization
* **Objective**: Implement virtualized draw ranges and check FPS thresholds.
* **Affected Modules**: Rendering loop.
* **Regression Risks**: Off-screen drawing clipping.
* **Verification**: Verify smooth 60 FPS scrolling with over 2,000 candles.
* **Complexity**: Low.
