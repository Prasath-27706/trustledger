# Indicator Rendering Architecture

This document defines the layout management, coordinate translations, pane layouts, and axis rendering details for active indicators plotted on the Apex Trading Terminal workspace.

---

## 1. Pane Management Architecture

The chart workspace separates the drawing canvas into stacked regions: a single **Main Plot Pane** and zero or more **Subpane Indicators**:

```
+--------------------------------------------------------+---------+
|                                                        |         |
|                 Main Plot Pane (Overlay)               |  Price  |
|                 (Candlesticks, SMA, EMA, VWAP)         |  Scale  |
|                                                        |  Axis   |
+--------------------------------------------------------+---------+
|             Subpane Indicator 1 (Volume, MACD)         |  Scale  |
+--------------------------------------------------------+---------+
|             Subpane Indicator 2 (RSI)                  |  Scale  |
+--------------------------------------------------------+---------+
|                 Horizontal Time Scale Axis             |         |
+--------------------------------------------------------+---------+
```

### Y-Coordinate Budget Calculations
The coordinate transformation calculations partition the overall `chartHeight` as follows:
* Each subpane is allocated a fixed height slice (`subpaneHeight = 65px`).
* `subpaneHeightTotal = subpaneCount * subpaneHeight`.
* `mainPlotHeight = chartHeight - bottomAxisHeight - subpaneHeightTotal`.
* The main candle renderer and overlay indicators restrict drawing to bounds `[0, mainPlotHeight]`.
* Subpanes are stacked sequentially starting at Y coord `mainPlotHeight` down to `mainPlotHeight + subpaneHeightTotal`.

---

## 2. Axis Behavior & Scale Transformations

### Overlay Indicators
* **Scaling**: Share the unified price transformation scale of the viewport (`pixelsPerPrice` and `centerPrice`).
* **Axis**: Coordinate conversions map values directly into the main right-side price axis scale.

### Subpane Indicators
* **Scaling**: Each subpane calculates its own independent coordinate range dynamically based on visible values:
  * For **RSI**: The range is fixed between `0.0` and `100.0`.
  * For **MACD / Volume**: Iterates through the visible index range `[startIdx, endIdx]` to find the maximum and minimum indicator output values (`minVal`, `maxVal`).
  * The local scale factor is:
    $$\text{Scale Factor} = \frac{\text{subpaneHeight} - 10}{\max\text{Val} - \min\text{Val}}$$
  * Local Y coord within the subpane stack is:
    $$Y = Y_{\text{start}} + \text{subpaneHeight} - 5 - \left(\frac{\text{Value} - \min\text{Val}}{\max\text{Val} - \min\text{Val}}\right) \times (\text{subpaneHeight} - 10)$$
* **Axis**: Guides (such as 30 and 70 thresholds for RSI, or zero level lines for MACD) are rendered inside the subpane axis, showing numeric labels on the right-side strip.

---

## 3. Synchronized Crosshair Behavior
* The vertical crosshair line spans the entire height of the canvas, passing through all subpanes and drawing a single time label at the bottom axis.
* Moving the mouse coordinates snaps the vertical guide line to the closest candlestick index center across all overlays and subpane datasets.
