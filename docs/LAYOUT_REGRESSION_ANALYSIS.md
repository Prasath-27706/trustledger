# Layout Regression Analysis

This document identifies the root causes, affected modules, resolved fixes, and regression risks for the layout and rendering issues observed in the chart engine.

---

## 1. Observed Issues & Root Causes

### Issue 1: Main Candlestick and Indicator Pane Clipping
* **Observed Behavior**: The candlestick renderer, RSI pane, and Volume pane stop rendering around the middle of the available width, leaving a large blank region of base background color between the price axis and the watchlist.
* **Root Cause**: Two competing instances of the `OrderFlowChart` were being initialized on the same canvas element:
  1. The auto-initialize IIFE in `orderflow_chart.js` (fired on `DOMContentLoaded` or a short timeout).
  2. The `initApp` function in `app.js` (fired on `DOMContentLoaded` in sequential order).
  
  Since the first instance (from `orderflow_chart.js`) was instantiated when the layout dimensions were still small/defaulted (800x450), it updated `this.canvas.width = 800` and `this.viewport.chartWidth = 800`.
  
  When the second instance (from `app.js`) ran, it saw `parent.clientWidth = 1112px`. It updated `this.canvas.width = 1112px`.
  
  However, in the first instance's `resizeCanvas()` check:
  `if (this.canvas.width !== w)` -> `1112 !== 1112` resolved to `false`.
  
  As a result, the first instance's `this.viewport.chartWidth` was NEVER updated to `1112px` and remained locked at `800px`. The first instance continued its `requestAnimationFrame` loop, drawing the price axis, grid lines, and indicators up to `800px` coordinates inside a `1112px` canvas buffer, causing the observed clipping.

### Issue 2: Large and Detached Future Margin
* **Observed Behavior**: The future margin is significantly larger than intended, and the price scale axis appears visually detached.
* **Root Cause**: `fitToScreen()` computed `centerBarIndex = this.bars.length - futureMargin`. This placed the last bar at a fixed offset to the *center* of the screen. On wider screens, this center-relative anchor shifted the last bar far to the left.
* **Solution**: Changed the anchoring equation to position the last bar relative to the **right plot edge**:
  `centerBarIndex = this.bars.length - 1 - (plotWidth / 2.0) / pixelsPerBar + futureMargin`

### Issue 3: Overflowing Volume Bars
* **Observed Behavior**: Volume bars display extremely tall, overflowing the subpane bounds.
* **Root Cause**: The volume subpane scale `minV` was calculated as the minimum volume in the visible range. When minimum volume was greater than 0, calculating `yZero = getSubpaneY(0.0)` yielded a negative percentage, producing a Y coordinate way below the subpane height limits.
* **Solution**: Set the scale base `minV` to `0.0` for the Volume indicator.

---

## 2. Affected Modules
* `frontend/orderflow_chart.js`:
  * `OrderFlowChart.resizeCanvas()`: Strengthened check to ensure viewport parameters are synchronized if `this.viewport.chartWidth !== w` or `this.viewport.chartHeight !== h`, even if the canvas HTML attributes match.
  * `OrderFlowChart.drawGrid()` & `OrderFlowChart.drawTimeAxis()`: Removed index boundaries capping to allow grid drawing in future margin space.
  * `OrderFlowChart.barToTime()`: Supported timeframe date extrapolation.
  * `OrderFlowChart.drawSubpaneIndicators()`: Enforce `minV = 0.0` for `volume` indicator.
* `frontend/app.js`:
  * `initApp()`: Added a check `if (!window.orderFlowChartInstance)` to prevent double-instantiation.

---

## 3. Verification Plan
* Verified that the chart stretches to full width, visual elements are aligned, and the double instance race condition is fully resolved. All unit tests pass cleanly (97 passed).
