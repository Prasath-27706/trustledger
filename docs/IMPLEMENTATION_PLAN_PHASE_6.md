# Implementation Plan — Phase 6: Workspace Engine

This plan defines the architecture, data models, layout management, and persistence strategy for the multi-chart **Workspace Engine** of the trading terminal.

---

## 1. Subsystem Architecture

```
+---------------------------------------------------------------+
|                     WorkspaceManager                           |
|  (Tabs, active workspace, CRUD lifecycle)                     |
+---------------------------------------------------------------+
         |                     |                      |
         v                     v                      v
+------------------+  +------------------+  +---------------------+
|  LayoutEngine    |  |  ChartInstance   |  |  LayoutSerializer   |
|  (Docking,       |  |  (Per-tab chart  |  |  (JSON save/load,   |
|   split panes,   |  |   state: symbol, |  |   auto-save, crash  |
|   ratios)        |  |   timeframe,     |  |   recovery)          |
|                  |  |   drawings, indi-|  |                     |
|                  |  |   cators)        |  |                     |
+------------------+  +------------------+  +---------------------+
```

### Core Components

1. **WorkspaceManager**: Central singleton managing workspace lifecycle — create, switch, rename, close workspaces (tabs). Stores array of `Workspace` objects.

2. **Workspace**: A single workspace tab containing:
   - `id`, `name` (e.g., "EUR/USD Analysis")
   - `layout` (LayoutEngine state)
   - `chartState` (symbol, timeframe, indicators, drawings)

3. **LayoutEngine**: Manages split-pane docking layout. Supports:
   - Single chart (default)
   - Horizontal split (2 charts side-by-side)
   - Vertical split (2 charts stacked)
   - Quad split (4 charts in grid)
   - Each pane tracks pane-specific state

4. **LayoutSerializer**: JSON serialization/deserialization with:
   - `saveWorkspace(name)` — persists to localStorage
   - `loadWorkspace(name)` — restores from localStorage
   - `autoSave()` — 60-second interval saving
   - `getCrashRecovery()` — loads last auto-saved state on startup

---

## 2. Data Models

```javascript
// Workspace
{
    id: string,
    name: string,
    layoutMode: 'single' | 'horizontal' | 'vertical' | 'quad',
    panes: PaneState[],
    createdAt: timestamp,
    modifiedAt: timestamp
}

// PaneState
{
    id: string,
    symbol: string,
    timeframe: string,
    chartType: 'candles' | 'footprint' | 'line',
    indicators: IndicatorConfig[],
    drawings: DrawingConfig[],
    viewport: { centerBarIndex, pixelsPerBar, centerPrice, pixelsPerPrice },
    position: { row, col, widthRatio, heightRatio }
}

// WorkspaceLayout (persisted)
{
    version: string,
    activeWorkspaceId: string,
    workspaces: Workspace[],
    lastAutoSave: timestamp
}
```

---

## 3. UI Components

- **Workspace Tab Bar**: Horizontal tab bar at top of chart section with + button
- **Layout Mode Selector**: Dropdown or button group (single, horizontal, vertical, quad)
- **Pane Container**: Each pane gets its own `<canvas>` element with independent chart engine
- **Symbol Search Modal**: Enhanced search with keyboard navigation

---

## 4. Testing Strategy

Write tests under `tests/test_workspace_engine.py` verifying:
1. Workspace CRUD operations (create, rename, delete, switch)
2. Layout serialization round-trip (save then load produces identical state)
3. Auto-save persistence with timestamp verification
4. Crash recovery loads the most recent snapshot
5. Multi-pane layout mode switching (single → split → quad)

---

## 5. Implementation Order

1. `workspace_engine.js` — WorkspaceManager + LayoutEngine + LayoutSerializer + Workspace class
2. Update `index.html` — Add tab bar and layout controls
3. Update `style.css` — Styles for tabs, layout, symbol search
4. Update `app.js` — Wire workspace lifecycle into app init
5. `tests/test_workspace_engine.py` — Automated test suite
